import logging
import os
from struct import pack
import re
import base64
from pyrogram.file_id import FileId
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import TEXT, ASCENDING
from pymongo.errors import DuplicateKeyError, OperationFailure, BulkWriteError
from info import USE_CAPTION_FILTER, FILES_DATABASE_URL, SECOND_FILES_DATABASE_URL, DATABASE_NAME, COLLECTION_NAME, MAX_BTN, DATA_DATABASE_URL, BAD_WORDS
import PTN, asyncio
from database.users_chats_db import data_db

logger = logging.getLogger(__name__)


def clean_file_name(value):
    """Remove configured promotional words and links while preserving the extension."""
    name = str(value or "").strip()
    name = re.sub(r"(?i)(?:https?://|www\.)\S+", " ", name)
    name = re.sub(r"(?<![A-Za-z0-9_])@[A-Za-z0-9_]{3,}", " ", name)
    stem, extension = os.path.splitext(name)
    for word in BAD_WORDS:
        stem = re.sub(
            rf"(?i)(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])",
            " ", stem
        )
    stem = re.sub(r"[._+\-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" ._-+")
    return f"{stem}{extension.lower()}" if stem else f"file{extension.lower()}"

client = AsyncIOMotorClient(FILES_DATABASE_URL)
db = client[DATABASE_NAME]
collection = db[COLLECTION_NAME]

second_client = None
second_db = None
second_collection = None

if SECOND_FILES_DATABASE_URL:
    second_client = AsyncIOMotorClient(SECOND_FILES_DATABASE_URL)
    second_db = second_client[DATABASE_NAME]
    second_collection = second_db[COLLECTION_NAME]

updates_collection = data_db['notified_media']

async def setup_database():
    try:
        await updates_collection.create_index(
            [("title", ASCENDING), ("year", ASCENDING)],
            unique=True,
            name="title_year_unique"
        )
        logger.info("DATA_DATABASE_URL update indexes created/verified.")
    except OperationFailure as e:
        if e.code == 85:  # IndexOptionsConflict
            logger.warning("DATA_DATABASE_URL update index conflict detected. Dropping old indexes and recreating...")
            await updates_collection.drop_indexes() 
            await updates_collection.create_index(
                [("title", ASCENDING), ("year", ASCENDING)],
                unique=True,
                name="title_year_unique"
            )
            logger.info("DATA_DATABASE_URL update indexes recreated successfully.")
        else:
            logger.exception(e)
            exit()

    try:
        await collection.create_index([("file_name", TEXT), ("caption", TEXT)], name="file_name_caption_text")
        logger.info("FILES_DATABASE_URL indexes created/verified.")
    except OperationFailure as e:
        if e.code == 85:  # IndexOptionsConflict
            logger.warning("FILES_DATABASE_URL index conflict detected. Dropping old text indexes and recreating...")
            await collection.drop_indexes() 
            await collection.create_index([("file_name", TEXT), ("caption", TEXT)], name="file_name_caption_text")
            logger.info("FILES_DATABASE_URL indexes recreated successfully.")
        elif 'quota' in str(e).lower():
            if not SECOND_FILES_DATABASE_URL:
                logger.error('Your FILES_DATABASE_URL quota is full, add SECOND_FILES_DATABASE_URL. (Bot will still work for searching)')
            else:
                logger.info('FILES_DATABASE_URL quota is full, relying on SECOND_FILES_DATABASE_URL')
        else:
            logger.exception(e)
            exit() 

    if SECOND_FILES_DATABASE_URL and second_collection is not None:
        try:
            await second_collection.create_index([("file_name", TEXT), ("caption", TEXT)], name="file_name_caption_text")
            logger.info("SECOND_FILES_DATABASE_URL indexes created/verified.")
        except OperationFailure as e:
            if e.code == 85:
                logger.warning("SECOND_FILES_DATABASE_URL index conflict detected. Dropping old text indexes and recreating...")
                await second_collection.drop_indexes()
                await second_collection.create_index([("file_name", TEXT), ("caption", TEXT)], name="file_name_caption_text")
                logger.info("SECOND_FILES_DATABASE_URL indexes recreated successfully.")
            else:
                logger.exception(e)
                exit()


async def second_db_count_documents():
    if second_collection is None:
        return 0
    return await second_collection.count_documents({})

async def db_count_documents():
    return await collection.count_documents({})


async def trigger_update_if_new(title, year, file_name=None, file_names=None, is_series=False):
    if not title:
        return
    normalized_title = str(title).strip().lower()
    try:
        await updates_collection.insert_one({
            "title": normalized_title, 
            "year": year
        })
        from database.users_chats_db import db
        if await db.get_movie_update():
            from utils import send_update
            asyncio.create_task(send_update(title, year, file_name=file_name, file_names=file_names, is_series=is_series))
    except DuplicateKeyError:
        pass


def extract_file_identity(file_name):
    """Extract the media title from the filename before its year/season marker."""
    cleaned = clean_file_name(file_name)
    stem = os.path.splitext(cleaned)[0]
    stem = re.sub(r"[._+\-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()

    season_match = re.search(
        r"(?i)(?<![a-z0-9])(?:s\s*0*\d{1,2}(?:\s*e\s*0*\d{1,4})?|season\s*0*\d{1,2}|\d{1,2}x\d{1,4})(?![a-z0-9])",
        stem
    )
    year_matches = list(re.finditer(r"(?<!\d)(?:18(?:8[89]|9\d)|19\d{2}|20[0-3]\d)(?!\d)", stem))
    year_boundary = next((match for match in year_matches if match.start() > 0), None)

    boundaries = []
    if season_match:
        boundaries.append((season_match.start(), "series"))
    if year_boundary:
        boundaries.append((year_boundary.start(), "year"))

    if boundaries:
        boundary_pos, _ = min(boundaries, key=lambda item: item[0])
        title_prefix = stem[:boundary_pos].strip(" ._-+")
    else:
        title_prefix = ""

    parsed = PTN.parse(stem)
    parsed_title = (parsed.get("title") or "").strip(" ._-+")
    if title_prefix:
        prefix_key = re.sub(r"[^a-z0-9]+", " ", title_prefix.casefold()).strip()
        parsed_key = re.sub(r"[^a-z0-9]+", " ", parsed_title.casefold()).strip()
        parsed_year = parsed.get("year")
        parsed_year_agrees = not parsed_year or not year_boundary or str(parsed_year) == year_boundary.group()
        # Prefer PTN's recognized title when it removes language/technical tags
        # from the end of the filename's title-before-year prefix.
        title = parsed_title if parsed_key and prefix_key.startswith(parsed_key) and parsed_year_agrees else title_prefix
    else:
        title = parsed_title or stem
    year = int(year_boundary.group()) if year_boundary else parsed.get("year")
    if not year_boundary and year and stem.startswith(str(year)):
        year = None
    is_series = bool(season_match)
    season_number = None
    if season_match:
        season_num_match = re.search(r"(?i)(?:s|season)\s*0*(\d{1,2})", season_match.group())
        if season_num_match:
            season_number = int(season_num_match.group(1))
        else:
            x_num_match = re.match(r"(\d{1,2})x", season_match.group(), re.I)
            if x_num_match:
                season_number = int(x_num_match.group(1))

    return {
        "title": re.sub(r"\s+", " ", title).strip(),
        "year": year,
        "is_series": is_series,
        "season": season_number
    }


def _normalize_request_title(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').casefold()).strip()


async def notify_matching_movie_requests(file_name):
    """Notify pending requesters when an exactly matching title is newly indexed."""
    try:
        parsed_file = PTN.parse(str(file_name or ''))
        uploaded_title = _normalize_request_title(parsed_file.get('title') or '')
        uploaded_year = parsed_file.get('year')
        if not uploaded_title:
            return

        from database.users_chats_db import db as user_db
        from utils import temp
        pending = await user_db.get_pending_movie_requests()
        for request in pending:
            parsed_request = PTN.parse(str(request.get('movie_name') or ''))
            requested_title = _normalize_request_title(parsed_request.get('title') or request.get('movie_name'))
            requested_year = parsed_request.get('year')
            if requested_title != uploaded_title:
                continue
            if requested_year and uploaded_year and str(requested_year) != str(uploaded_year):
                continue
            try:
                await temp.BOT.send_message(
                    int(request['user_id']),
                    "🎉 <b>GOOD NEWS! YOUR REQUEST IS AVAILABLE</b>\n\n"
                    f"🎬 <b>Title:</b> {request['movie_name']}\n\n"
                    "✅ Your requested title has been uploaded successfully.\n"
                    f"🔎 <a href=\"https://t.me/{temp.U_NAME}\">Search now</a>\n\n"
                    "❤️ Thank you for using our bot!",
                    disable_web_page_preview=True
                )
                await user_db.complete_movie_request(request['req_id'])
                logger.info("Fulfilled movie request %s for user %s", request['req_id'], request['user_id'])
            except Exception:
                logger.info(
                    "Could not notify requester %s for %s; request remains pending",
                    request.get('user_id'), request.get('movie_name'), exc_info=True
                )
    except Exception:
        logger.exception("Automatic movie-request matching failed for %s", file_name)


async def _insert_file_batch(target_collection, documents):
    """Insert a batch and return one status per document."""
    statuses = ['suc'] * len(documents)
    try:
        await target_collection.insert_many(documents, ordered=False)
    except BulkWriteError as exc:
        for error in (exc.details or {}).get('writeErrors', []):
            index = error.get('index')
            if index is not None and 0 <= index < len(statuses):
                statuses[index] = 'dup' if error.get('code') == 11000 else 'err'
    return statuses


async def save_files(media_items):
    """Save multiple Telegram media records using MongoDB bulk insertion."""
    if not media_items:
        return []
    documents, metadata, statuses = [], [], []
    for media in media_items:
        try:
            file_id = unpack_new_file_id(media.file_id)
            file_name = re.sub(r"@\w+|(_|\-|\.|\+)", " ", clean_file_name(media.file_name))
            file_caption = file_name
            identity = extract_file_identity(file_name)
            documents.append({'_id': file_id, 'file_name': file_name, 'file_size': media.file_size, 'caption': file_caption})
            metadata.append((identity.get('title'), identity.get('year'), file_name, identity.get('is_series', False)))
            statuses.append(None)
        except Exception:
            logger.exception("Could not prepare a media record for indexing")
            documents.append(None)
            metadata.append((None, None, None, False))
            statuses.append('err')

    valid_docs = [doc for doc in documents if doc is not None]
    valid_indices = [i for i, doc in enumerate(documents) if doc is not None]
    if not valid_docs:
        return statuses
    try:
        inserted = await _insert_file_batch(collection, valid_docs)
    except OperationFailure as exc:
        if not (SECOND_FILES_DATABASE_URL and second_collection is not None):
            logger.error("Primary database rejected batch insert: %s", exc)
            inserted = ['err'] * len(valid_docs)
        else:
            try:
                inserted = await _insert_file_batch(second_collection, valid_docs)
            except Exception:
                logger.exception("Secondary database batch insert failed")
                inserted = ['err'] * len(valid_docs)
    except Exception:
        logger.exception("Primary database batch insert failed")
        inserted = ['err'] * len(valid_docs)

    update_groups = {}
    for original_index, status in zip(valid_indices, inserted):
        statuses[original_index] = status
        if status == 'suc':
            title, year, file_name, is_series = metadata[original_index]
            logger.info("Saved - %s", documents[original_index]['file_name'])
            await notify_matching_movie_requests(file_name)
            if title:
                group_key = (str(title).strip().lower(), year)
                group = update_groups.setdefault(group_key, {
                    "title": title, "year": year, "file_names": [], "is_series": False
                })
                group["file_names"].append(file_name)
                group["is_series"] = group["is_series"] or is_series
        elif status == 'dup':
            logger.info("Already Saved - %s", documents[original_index]['file_name'])

    for group in update_groups.values():
        await trigger_update_if_new(
            group["title"],
            group["year"],
            file_names=group["file_names"],
            is_series=group["is_series"]
        )
    return statuses


async def save_file(media):
    """Compatibility wrapper for automatic single-message indexing."""
    statuses = await save_files([media])
    return statuses[0] if statuses else 'err'


async def get_search_results(query):
    query = str(query).strip()
    if not query:
        recent_limit = 100  # default limit for fetching recently added files
        results = []

        cursor1 = collection.find({}).sort("_id", -1).limit(recent_limit)
        docs1 = await cursor1.to_list(length=recent_limit)
        results.extend(docs1)

        if SECOND_FILES_DATABASE_URL and second_collection is not None and len(results) < recent_limit:
            remaining_limit = recent_limit - len(results)
            cursor2 = second_collection.find({}).sort("_id", -1).limit(remaining_limit)
            docs2 = await cursor2.to_list(length=remaining_limit)
            results.extend(docs2)

        return results

    import PTN
    import re

    # Explicitly recognize season-only and season+episode searches such as:
    # "Dark S02", "Dark Season 2", "Dark S02E03".
    # PTN does not consistently extract a season when the query ends at S01/S02.
    season_query = re.search(
        r'(?i)(?:^|\s)(?:s|season)\s*0*(\d{1,2})'
        r'(?:\s*e(?:p|pisode)?\s*0*(\d{1,4}))?\s*$',
        query
    )
    query_season = int(season_query.group(1)) if season_query else None
    query_episode = int(season_query.group(2)) if season_query and season_query.group(2) else None

    title_query = query[:season_query.start()].strip() if season_query else query
    parsed = PTN.parse(title_query or query)
    title = (parsed.get("title") or title_query or query).strip()

    title_words = [re.escape(word) for word in title.split()]
    if not title_words:
        return []

    raw_pattern = r'[\s\.\+\-_]+'.join(title_words) if len(title_words) > 1 else r'\b' + re.escape(title) + r'\b'

    and_conditions = [{"$regex": raw_pattern, "$options": "i"}]

    year = parsed.get("year")
    season = query_season if query_season is not None else parsed.get("season")
    episode = query_episode if query_episode is not None else parsed.get("episode")

    if year:
        and_conditions.append({"$regex": rf"\b{re.escape(str(year))}\b", "$options": "i"})

    if season is not None:
        season_number = int(season)
        # The character after S02 may be E in filenames like S02E01,
        # so use a non-digit lookahead instead of requiring a word boundary.
        and_conditions.append({
            "$regex": rf"(?i)(?:^|[^a-z0-9])(?:s|season)[\s\.\-_]*0*{season_number}(?=$|[^0-9])"
        })

    if episode is not None:
        and_conditions.append({
            "$regex": rf"(?i)(?:^|[^a-z0-9])(?:e|episode|ep)[\s\.\-_]*0*{int(episode)}(?=$|[^0-9])"
        })
    if parsed.get("language"):
        and_conditions.append({"$regex": rf"\b{re.escape(str(parsed['language']))}\b", "$options": "i"})
    if parsed.get("resolution"):
        and_conditions.append({"$regex": rf"\b{re.escape(str(parsed['resolution']))}\b", "$options": "i"})
    if parsed.get("quality"):
        and_conditions.append({"$regex": rf"\b{re.escape(str(parsed['quality']))}\b", "$options": "i"})
    if parsed.get("codec"):
        and_conditions.append({"$regex": rf"\b{re.escape(str(parsed['codec']))}\b", "$options": "i"})

    db_query_list = [{"file_name": cond} for cond in and_conditions]
    search_filter = {"$or": [{"$and": db_query_list}]}

    if USE_CAPTION_FILTER:
        caption_query_list = [{"caption": cond} for cond in and_conditions]
        search_filter["$or"].append({"$and": caption_query_list})

    results = []

    cursor1 = collection.find(search_filter)
    docs1 = await cursor1.to_list(length=None)
    results.extend(docs1)

    if SECOND_FILES_DATABASE_URL and second_collection is not None:
        cursor2 = second_collection.find(search_filter)
        docs2 = await cursor2.to_list(length=None)
        results.extend(docs2)

    return results

async def delete_all_files():
    """Delete every indexed file from both configured file databases."""
    result1 = await collection.delete_many({})
    total_deleted = result1.deleted_count

    if SECOND_FILES_DATABASE_URL and second_collection is not None:
        result2 = await second_collection.delete_many({})
        total_deleted += result2.deleted_count

    return total_deleted


async def delete_files(query):
    query = query.strip()
    if not query:
        raw_pattern = '.'
    elif ' ' not in query:
        raw_pattern = r'(\b|[\.\+\-_])' + query + r'(\b|[\.\+\-_])'
    else:
        raw_pattern = query.replace(' ', r'.*[\s\.\+\-_]')
    
    try:
        regex = re.compile(raw_pattern, flags=re.IGNORECASE)
    except:
        regex = query
        
    filter_query = {'file_name': regex}
    
    result1 = await collection.delete_many(filter_query)
    total_deleted = result1.deleted_count
    
    if SECOND_FILES_DATABASE_URL and second_collection is not None:
        result2 = await second_collection.delete_many(filter_query)
        total_deleted += result2.deleted_count
    
    return total_deleted


async def get_file_details(query):
    file_details = await collection.find_one({'_id': query})
    if not file_details and SECOND_FILES_DATABASE_URL and second_collection is not None:
        file_details = await second_collection.find_one({'_id': query})
    return file_details


def encode_file_id(s: bytes) -> str:
    r = b""
    n = 0
    for i in s + bytes([22]) + bytes([4]):
        if i == 0:
            n += 1
        else:
            if n:
                r += b"\x00" + bytes([n])
                n = 0
            r += bytes([i])
    return base64.urlsafe_b64encode(r).decode().rstrip("=")

def unpack_new_file_id(new_file_id):
    decoded = FileId.decode(new_file_id)
    file_id = encode_file_id(
        pack(
            "<iiqq",
            int(decoded.file_type),
            decoded.dc_id,
            decoded.media_id,
            decoded.access_hash
        )
    )
    return file_id

