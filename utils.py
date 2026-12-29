from pyrogram.errors import UserNotParticipant, FloodWait
from info import FORCE_SUB_CHANNELS, LONG_IMDB_DESCRIPTION, ADMINS, IS_PREMIUM, TIME_ZONE, TMDB_API_KEY, USE_CAPTION_FILTER, UPDATES_SEND_CHANNEL, FILMS_LINK, REQUEST_FORCE_SUB_CHANNEL, BIN_CHANNEL, BAD_WORDS
import asyncio, os, io, tempfile
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from pyrogram import enums
import re
from datetime import datetime
from database.users_chats_db import db
from shortzy import Shortzy
import aiohttp, pytz
from Script import script


class temp(object):
    START_TIME = 0
    BANNED_USERS = []
    BANNED_CHATS = []
    ME = None
    CANCEL = False
    U_NAME = None
    B_NAME = None
    SETTINGS = {}
    VERIFICATIONS = {}
    GET_ALL_FILES = {}
    USERS_CANCEL = False
    SPELL_CHECK = {}
    GROUPS_CANCEL = False
    BOT = None
    PREMIUM = {}


WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"
COMMONS_API_ENDPOINT = "https://commons.wikimedia.org/w/api.php"
WIKIDATA_HEADERS = {
    "User-Agent": "NovaFilterBot/2.0 (contact@example.com)"
}


async def query_wikidata(sparql_query, timeout_seconds=15):
    """Send SPARQL query to Wikidata asynchronously."""
    params = {"query": sparql_query, "format": "json"}
    try:
        timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        async with aiohttp.ClientSession(timeout=timeout, headers=WIKIDATA_HEADERS) as session:
            async with session.get(WIKIDATA_ENDPOINT, params=params) as resp:
                if resp.status == 200:
                    return await resp.json()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Error querying Wikidata: {e}")
    return None


async def get_image_url_from_commons(filename_or_url, width=400, timeout_seconds=15):
    """
    Use Wikimedia Commons API to convert a filename or Wikimedia Commons file URL
    to a direct thumbnail/poster URL.
    """
    if not filename_or_url:
        return None

    filename = filename_or_url.strip()
    if "/" in filename:
        filename = filename.split("/")[-1]

    import urllib.parse
    filename = urllib.parse.unquote(filename)
    if filename.lower().startswith("file:"):
        filename = filename[5:]

    title = f"File:{filename}"
    params = {
        "action": "query",
        "titles": title,
        "prop": "imageinfo",
        "iiprop": "url",
        "iiurlwidth": width,
        "format": "json"
    }
    try:
        timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        async with aiohttp.ClientSession(timeout=timeout, headers=WIKIDATA_HEADERS) as session:
            async with session.get(COMMONS_API_ENDPOINT, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    pages = data.get("query", {}).get("pages", {})
                    for page in pages.values():
                        imageinfo = page.get("imageinfo", [])
                        if imageinfo:
                            return imageinfo[0].get("thumburl") or imageinfo[0].get("url")
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Error fetching image for {filename}: {e}")
    return None


async def search_bengali_films_wikidata(title_filter=None, year=None, with_posters=True):
    """
    Search for Bengali films using Wikidata SPARQL and Commons API.
    Returns a list of matching films with metadata.
    """
    query = """
    SELECT DISTINCT ?film ?filmLabel ?year ?imdbId ?image WHERE {
      ?film wdt:P31 wd:Q11424 .          # instance of: film
      ?film wdt:P364 wd:Q9610 .          # original language: Bengali
      OPTIONAL { ?film wdt:P577 ?date . BIND(YEAR(?date) AS ?year) }
      OPTIONAL { ?film wdt:P345 ?imdbId . }
      OPTIONAL { ?film wdt:P18 ?image . } # P18: image (poster/related image)
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en,bn". }
    }
    ORDER BY ?year
    """
    results = await query_wikidata(query)
    if not results:
        return []

    films = []
    bindings = results.get('results', {}).get('bindings', [])
    for binding in bindings:
        film_title = binding.get('filmLabel', {}).get('value', 'Unknown')
        film_year = binding.get('year', {}).get('value')

        if title_filter and title_filter.lower() not in film_title.lower():
            continue
        if year and film_year and str(year) != str(film_year):
            continue

        image_filename = binding.get('image', {}).get('value')
        poster_url = None
        if with_posters and image_filename:
            poster_url = await get_image_url_from_commons(image_filename)

        films.append({
            'title': film_title,
            'year': film_year or "N/A",
            'imdb_id': binding.get('imdbId', {}).get('value', 'N/A'),
            'wikidata_url': binding.get('film', {}).get('value', ''),
            'image_filename': image_filename,
            'poster_url': poster_url
        })
    return films


SMALL_CAPS_TRANS = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"
)

def to_small_caps(text: str) -> str:
    if not text:
        return ""
    return str(text).translate(SMALL_CAPS_TRANS)


def get_plan_name(days):
    plan_names = {
        7: "1 Week",
        14: "2 Weeks",
        21: "3 Weeks",
        30: "1 Month",
        60: "2 Months",
        90: "3 Months",
        180: "6 Months",
        365: "1 Year"
    }
    if days in plan_names:
        return f"{plan_names[days]} Plan"
    return f"{days} Days Plan"


def clean_movie_update_title(value):
    """Remove source handles and configured promo terms from metadata lookup titles."""
    title = str(value or "").strip()
    title = re.sub(r"(?<![A-Za-z0-9_])@[A-Za-z0-9_]{3,}", " ", title)
    for word in BAD_WORDS:
        title = re.sub(
            rf"(?i)(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])",
            " ", title
        )
    return re.sub(r"\s+", " ", title).strip(" ._-+")


async def send_update(title, year, file_name=None, file_names=None, is_series=False):
    if not await db.get_movie_update():
        return
    if not UPDATES_SEND_CHANNEL:
        return

    # Keep the upload's original filename untouched; sanitize only the metadata title.
    title = clean_movie_update_title(title)
    if not title:
        title = clean_movie_update_title(file_name or "")
    if not title:
        return
    btn = [[
        InlineKeyboardButton('📥 Request from Here 📥', url=FILMS_LINK)
    ]]

    raw_names = file_names or ([file_name] if file_name else [])
    raw_name = " ".join(str(name or "") for name in raw_names)

    # Collect episode numbers separately for every season represented in this upload batch.
    season_episodes = {}
    season_only_numbers = set()
    for name in raw_names:
        name = str(name or "")
        for match in re.finditer(
            r'\bS(?P<season>\d{1,2})\s*E(?P<episode>\d{1,3})\b',
            name, re.IGNORECASE
        ):
            season = int(match.group("season"))
            episode = int(match.group("episode"))
            season_episodes.setdefault(season, set()).add(episode)
        for match in re.finditer(
            r'\bS(?P<season>\d{1,2})(?!\s*E\d)|\bSeason\s*(?P<season_word>\d{1,2})\b',
            name, re.IGNORECASE
        ):
            season_only_numbers.add(int(match.group("season") or match.group("season_word")))

    season_numbers = sorted(set(season_episodes) | season_only_numbers)
    season_number = season_numbers[0] if season_numbers else None
    qualities = list(dict.fromkeys(re.findall(
        r'(?<!\d)(?:2160p|1440p|1080p|720p|480p|360p)(?!\d)',
        raw_name, re.IGNORECASE
    )))
    qualities = ", ".join(q.lower() for q in qualities) if qualities else "N/A"

    data = await get_poster(
        f"{title} {year}",
        media_type_hint="tv" if is_series else None,
        season_number=season_number
    )
    if not data:
        _year = f"({year})" if year else ""
        await temp.BOT.send_message(chat_id=UPDATES_SEND_CHANNEL, text=f"✅ New Added ✅\n\n🏷 Title: {title.title()} {_year}", reply_markup=InlineKeyboardMarkup(btn))
        return
    caption = script.NEW_ADDED_TEMPLATE.format(
        title=data['title'],
        kind=data['kind'],
        votes=data['votes'],
        tmdb_id=data["tmdb_id"],
        runtime=data["runtime"],
        release_date=data['release_date'],
        year=data['year'],
        genres=data['genres'],
        plot=data['plot'],
        rating=data['rating'],
        url=data['url'],
        languages=data['languages'],
        countries=data['countries']
    )
    if data.get("kind") == "tv":
        season_line = (
            "🔅 Sᴇᴀsᴏɴ: " + ", ".join(f"{season:02d}" for season in season_numbers)
            if season_numbers else "🔅 Sᴇᴀsᴏɴ: N/A"
        )

        episode_parts = []
        for season in season_numbers:
            episodes = sorted(season_episodes.get(season, set()))
            if episodes:
                # Display contiguous episode coverage as a range; preserve gaps as separate ranges.
                ranges = []
                start = previous = episodes[0]
                for episode in episodes[1:]:
                    if episode == previous + 1:
                        previous = episode
                        continue
                    ranges.append((start, previous))
                    start = previous = episode
                ranges.append((start, previous))
                formatted_ranges = [
                    str(first) if first == last else f"{first} - {last}"
                    for first, last in ranges
                ]
                episode_parts.append(f"S{season:02d} : " + ", ".join(formatted_ranges))
            else:
                # Season-only / complete-pack filenames retain the TMDb fallback.
                count = data.get("season_episode_count") if season == season_number else None
                episode_parts.append(
                    f"S{season:02d} : 1 - {count}, COMBINED"
                    if count else f"S{season:02d} : COMBINED"
                )

        episode_line = (
            "🔹 Eᴘɪsᴏᴅᴇs: " + ", ".join(episode_parts)
            if episode_parts else "🔹 Eᴘɪsᴏᴅᴇs: N/A"
        )
        extra_lines = (
            f"\n\n📌 Qᴜᴀʟɪᴛʏ: {qualities}"
            f"\n{season_line}\n{episode_line}"
        )
        caption = caption.replace("</b>", f"</b>{extra_lines}", 1)

    # Always generate movie-update artwork; original posters are for search results only.
    poster_path = await generate_poster_image(data)
    if poster_path:
        try:
            await temp.BOT.send_photo(chat_id=UPDATES_SEND_CHANNEL, photo=poster_path, caption=caption, reply_markup=InlineKeyboardMarkup(btn))
        finally:
            if os.path.exists(poster_path):
                try:
                    os.remove(poster_path)
                except Exception:
                    pass
    else:
        await temp.BOT.send_message(chat_id=UPDATES_SEND_CHANNEL, text=caption, reply_markup=InlineKeyboardMarkup(btn), link_preview_options=LinkPreviewOptions(is_disabled=True))


async def handle_next_back(data, offset=0, max_results=0):
    out_data = data[offset:][:max_results]
    total_results = len(data)
    next_offset = offset + max_results
    if next_offset >= total_results:
        next_offset = 0
    return out_data, next_offset, total_results

async def is_subscribed(bot, query):
    btn = []
    if await is_premium(query.from_user.id, bot):
        return btn
    fsub = await db.get_fsub()
    fsub_channels = fsub if fsub else FORCE_SUB_CHANNELS
    if fsub_channels:
        for id in fsub_channels.split(' '):
            if not id.strip():
                continue
            try:
                chat = await bot.get_chat(int(id))
                try:
                    await bot.get_chat_member(int(id), query.from_user.id)
                except UserNotParticipant:
                    invite_link = chat.invite_link or f"https://t.me/c/{str(id).replace('-100', '')}"
                    btn.append(
                        [InlineKeyboardButton(f'📢 Join : {chat.title}', url=invite_link)]
                    )
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Error checking fsub for channel {id}: {e}")

    req_fsub = await db.get_req_fsub()
    req_fsub_channel = req_fsub if req_fsub else REQUEST_FORCE_SUB_CHANNEL
    if req_fsub_channel:
        for id in req_fsub_channel.split(' '):
            if not id.strip():
                continue
            try:
                if not await db.find_join_req(query.from_user.id, int(id)):
                    chat = await bot.get_chat(int(id))
                    try:
                        await bot.get_chat_member(int(id), query.from_user.id)
                    except UserNotParticipant:
                        url = await bot.create_chat_invite_link(int(id), creates_join_request=True)
                        btn.append(
                            [InlineKeyboardButton(f'✨ Request : {chat.title}', url=url.invite_link)]
                        )
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Error checking req_fsub for channel {id}: {e}")
    return btn


async def upload_image(file_path):
    """Upload an image to the bot's Telegram media channel and return its reusable file_id."""
    try:
        if not temp.BOT:
            raise RuntimeError("Bot client is not initialized")
        message = await temp.BOT.send_photo(
            chat_id=BIN_CHANNEL,
            photo=file_path,
            caption="Generated image asset"
        )
        photo = message.photo[-1]
        file_id = photo.file_id
        try:
            await message.delete()
        except Exception:
            pass
        return file_id
    except Exception as e:
        import logging
        logging.getLogger(__name__).error("Error uploading image to Telegram media channel: %s", e)
        return None



# Short-lived cache for the Cloudflare exact-title metadata endpoint.
_IMDB_FALLBACK_CACHE = {}

async def _search_imdb_fallback(title, year=None, media_type_hint=None):
    """Fetch one exact title from the Cloudflare IMDb-first/TMDb-fallback API."""
    import logging

    def normalize(value):
        return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())

    cache_key = (normalize(title), str(year or ""), media_type_hint or "")
    now = asyncio.get_running_loop().time()
    cached = _IMDB_FALLBACK_CACHE.get(cache_key)
    if cached and now - cached[0] < 900:
        return cached[1]

    endpoint = os.getenv(
        "IMDB_API_URL",
        "https://imdb-api-web.mrrobot4433.workers.dev/search"
    ).strip()
    params = {"query": title}
    if year:
        params["year"] = str(year)
    if media_type_hint == "tv":
        params["type"] = "tvSeries"
    elif media_type_hint == "movie":
        params["type"] = "movie"

    timeout = aiohttp.ClientTimeout(total=12, connect=4)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(endpoint, params=params) as response:
                if response.status != 200:
                    _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
                    return None
                payload = await response.json(content_type=None)

        if not isinstance(payload, dict) or not payload.get("found"):
            _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
            return None

        item = payload.get("result") or {}
        matched = payload.get("matched") or {}
        candidate_title = matched.get("title") or item.get("title")
        candidate_year = matched.get("year") or item.get("year")
        candidate_type = str(matched.get("type") or "").lower()

        # Defend the bot against malformed or unexpected API responses.
        if not candidate_title or normalize(candidate_title) != normalize(title):
            _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
            return None
        if year and str(candidate_year or "") != str(year):
            _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
            return None
        if media_type_hint == "tv" and candidate_type not in ("tvseries", "tv"):
            _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
            return None
        if media_type_hint == "movie" and candidate_type not in ("movie", "tvmovie"):
            _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
            return None

        release = (item.get("releaseDetailed") or {}).get("date")
        if not release:
            release = str(candidate_year) if candidate_year else "N/A"
        rating = item.get("rating") or {}
        genres = item.get("genre") or [
            g.get("name") for g in (item.get("genres") or []) if g.get("name")
        ]
        languages = item.get("spokenLanguages") or []
        language_text = ", ".join(
            f"#{str(x.get('language') or x.get('id')).title().replace(' ', '')}"
            for x in languages if x.get("language") or x.get("id")
        ) or "N/A"
        countries = (item.get("releaseDetailed") or {}).get("originLocations") or []
        country_text = ", ".join(
            f"#{str(x.get('country') or x.get('cca2')).title()}"
            for x in countries if x.get("country") or x.get("cca2")
        ) or "N/A"
        cast = item.get("actors") or []
        directors = item.get("directors") or []
        writers = item.get("writers") or []
        is_tv = candidate_type in ("tvseries", "tv")
        runtime = item.get("runtime") or "N/A"
        poster = item.get("image") or next(iter(item.get("images") or []), None)
        backdrop = next(
            (image for image in (item.get("images") or []) if image != poster),
            poster
        )
        imdb_id = item.get("id") or matched.get("id")
        imdb_url = item.get("imdb") or matched.get("imdb")
        tmdb_url = item.get("tmdb") or matched.get("tmdb")
        tmdb_id = item.get("tmdbId") or "N/A"

        result = {
            "title": item.get("title") or candidate_title,
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "kind": "tv" if is_tv else "movie",
            "seasons": len(item.get("seasons") or []) or None,
            "episodes": None,
            "season_episode_count": None,
            "languages": language_text,
            "countries": country_text,
            "release_date": release,
            "year": str(candidate_year) if candidate_year else None,
            "genres": ", ".join(
                f"#{str(g).title().replace(' ', '').replace('-', '')}" for g in genres
            ) if genres else "N/A",
            "runtime": runtime,
            "rating": rating.get("star", "N/A"),
            "votes": rating.get("count", "N/A"),
            "poster": poster,
            "backdrop": backdrop,
            "logo": None,
            "plot": item.get("plot") or "N/A",
            "director": ", ".join(directors[:3]) if directors else "N/A",
            "actors": ", ".join(cast[:7]) if cast else "N/A",
            "writers": ", ".join(writers[:5]) if writers else "N/A",
            "url": tmdb_url or imdb_url or "",
            "source": item.get("source") or matched.get("source") or "imdb",
        }
        _IMDB_FALLBACK_CACHE[cache_key] = (now, result)
        return result
    except Exception as exc:
        logging.getLogger(__name__).warning("Cloudflare exact-title API failed: %s", exc)
        _IMDB_FALLBACK_CACHE[cache_key] = (now, None)
        return None

async def get_poster(query, media_type_hint=None, season_number=None):
    query = query.strip()
    
    import PTN
    parsed = PTN.parse(query)
    title = parsed.get("title", query)
    year = parsed.get("year", None)

    # 1. Cloudflare API is the primary metadata source (IMDb first, exact TMDb fallback).
    cloudflare_data = await _search_imdb_fallback(
        title, year, media_type_hint=media_type_hint
    )
    if cloudflare_data:
        # Keep the existing internal shape used by captions and poster generation.
        if not cloudflare_data.get("url"):
            cloudflare_data["url"] = (
                f"https://www.imdb.com/title/{cloudflare_data['imdb_id']}"
                if cloudflare_data.get("imdb_id") else ""
            )
        return cloudflare_data

    # 2. Direct TMDb lookup remains the backup when Cloudflare is unavailable
    # or cannot provide a usable exact match.
    if TMDB_API_KEY:
        TMDB_BASE = "https://api.themoviedb.org/3"
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            search_type = "tv" if media_type_hint == "tv" else "multi"
            url = f"{TMDB_BASE}/search/{search_type}"
            params = {
                "api_key": TMDB_API_KEY,
                "query": title
            }
            res = None
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status == 200:
                        res = await resp.json()
            except Exception:
                res = None

            results = [
                r for r in (res.get("results", []) if res else [])
                if (r.get("media_type") in ["movie", "tv"] if search_type == "multi" else True)
                and (media_type_hint != "tv" or search_type == "tv" or r.get("media_type") == "tv")
            ]

            if results:
                if year:
                    filtered = []
                    for r in results:
                        release = r.get("release_date") or r.get("first_air_date")
                        if release and release.startswith(str(year)):
                            filtered.append(r)
                    if filtered:
                        results = filtered

                data = results[0]
                tmdb_id = data["id"]
                media_type = data.get("media_type") or ("tv" if search_type == "tv" else "movie")

                full_data = None
                try:
                    async with session.get(
                        f"{TMDB_BASE}/{media_type}/{tmdb_id}",
                        params={"api_key": TMDB_API_KEY}
                    ) as resp:
                        if resp.status == 200:
                            full_data = await resp.json()
                except Exception:
                    full_data = None

                if full_data:
                    data = full_data
                    credits = {}
                    try:
                        async with session.get(
                            f"{TMDB_BASE}/{media_type}/{tmdb_id}/credits",
                            params={"api_key": TMDB_API_KEY}
                        ) as resp:
                            if resp.status == 200:
                                credits = await resp.json()
                    except Exception:
                        credits = {}
                    crew = credits.get("crew", [])
                    if media_type == "tv":
                        creators = data.get("created_by", [])
                        director = ", ".join(person.get("name", "") for person in creators[:3] if person.get("name"))
                    else:
                        directors = [person.get("name", "") for person in crew if person.get("job") == "Director"]
                        director = ", ".join(directors[:3])
                    actors = ", ".join(person.get("name", "") for person in credits.get("cast", [])[:7] if person.get("name"))
                    movie_title = data.get("title") or data.get("name")
                    poster = f"https://image.tmdb.org/t/p/original{data['poster_path']}" if data.get("poster_path") else None
                    backdrop = f"https://image.tmdb.org/t/p/w1280{data['backdrop_path']}" if data.get("backdrop_path") else None
                    logo = None
                    try:
                        async with session.get(
                            f"{TMDB_BASE}/{media_type}/{tmdb_id}/images",
                            params={"api_key": TMDB_API_KEY, "include_image_language": "en,null"}
                        ) as resp:
                            if resp.status == 200:
                                img_res = await resp.json()
                                logos = img_res.get("logos", [])
                                if logos:
                                    en_logos = [l for l in logos if l.get("iso_639_1") == "en"]
                                    selected_logo = en_logos[0] if en_logos else logos[0]
                                    if selected_logo.get("file_path"):
                                        logo = f"https://image.tmdb.org/t/p/w500{selected_logo['file_path']}"
                    except Exception as e:
                        import logging
                        logging.getLogger(__name__).error(f"Error fetching tmdb logo: {e}")

                    season_episode_count = None
                    if media_type == "tv" and season_number is not None:
                        try:
                            async with session.get(
                                f"{TMDB_BASE}/tv/{tmdb_id}/season/{season_number}",
                                params={"api_key": TMDB_API_KEY}
                            ) as resp:
                                if resp.status == 200:
                                    season_info = await resp.json()
                                    season_episode_count = len(season_info.get("episodes", [])) or None
                        except Exception:
                            season_episode_count = None

                    release_date = data.get("release_date") or data.get("first_air_date") or "N/A"
                    genres_list = data.get("genres", [])
                    genres = ", ".join([f"#{g['name'].title().replace(' ', '').replace('-', '')}" for g in genres_list]) if genres_list else "N/A"

                    if media_type == "movie":
                        runtime_val = data.get("runtime")
                    else:
                        ep_rt = data.get("episode_run_time")
                        runtime_val = ep_rt[0] if ep_rt else None
                    runtime = f"{runtime_val} min" if runtime_val else "N/A"

                    plot = data.get("overview")
                    plot = plot if LONG_IMDB_DESCRIPTION else (str(plot)[:200] if plot else "N/A")
                    rating = data.get("vote_average") or "N/A"
                    votes = data.get("vote_count") or "N/A"

                    langs_list = data.get("spoken_languages", [])
                    languages = ", ".join([f"#{l['english_name'].title().replace(' ', '').replace('-', '')}" for l in langs_list]) if langs_list else "N/A"

                    countries_list = data.get("production_countries", [])
                    countries = ", ".join([f"#{c['name'].title().replace(' ', '').replace('-', '')}" for c in countries_list]) if countries_list else "N/A"

                    result = {
                        "title": movie_title,
                        "tmdb_id": tmdb_id,
                        "kind": media_type,
                        "seasons": data.get("number_of_seasons") if media_type == "tv" else None,
                        "episodes": data.get("number_of_episodes") if media_type == "tv" else None,
                        "season_episode_count": season_episode_count,
                        "languages": languages,
                        "countries": countries,
                        "release_date": release_date,
                        "year": release_date[:4] if release_date and release_date != "N/A" else None,
                        "genres": genres,
                        "runtime": runtime,
                        "rating": rating,
                        "votes": votes,
                        "poster": poster,
                        "backdrop": backdrop,
                        "logo": logo,
                        "plot": plot,
                        "director": director or "N/A",
                        "actors": actors or "N/A",
                        "url": f"https://www.themoviedb.org/{media_type}/{tmdb_id}"
                    }
                    # IMDb search is a fallback only for fields its endpoint exposes.
                    if not result.get("poster") or not result.get("year"):
                        imdb_fallback = await _search_imdb_fallback(
                            title, year, media_type_hint=media_type
                        )
                        if imdb_fallback:
                            if not result.get("poster"):
                                result["poster"] = imdb_fallback.get("poster")
                                result["backdrop"] = result.get("backdrop") or imdb_fallback.get("backdrop")
                            if not result.get("year"):
                                result["year"] = imdb_fallback.get("year")
                            result["imdb_id"] = imdb_fallback.get("imdb_id")
                    return result

    # 3. Fallback to Wikidata for Bengali films if metadata sources did not match.
    # Never use a movie-only fallback for a filename identified as a TV series.
    if media_type_hint != "tv":
        try:
            bengali_results = await search_bengali_films_wikidata(title_filter=title, year=year, with_posters=True)
            if bengali_results:
                b_film = bengali_results[0]
                b_year = b_film.get("year")
                imdb_id = b_film.get("imdb_id")
                release_date = str(b_year) if b_year and b_year != "N/A" else "N/A"
                film_url = f"https://www.imdb.com/title/{imdb_id}" if imdb_id and imdb_id != "N/A" else (b_film.get("wikidata_url") or "")
                result = {
                    "title": b_film.get("title") or title,
                    "tmdb_id": imdb_id if imdb_id and imdb_id != "N/A" else "N/A",
                    "imdb_id": imdb_id if imdb_id and imdb_id != "N/A" else None,
                    "kind": "movie",
                    "languages": "#Bengali",
                    "countries": "#India",
                    "release_date": release_date,
                    "year": str(b_year) if b_year and b_year != "N/A" else None,
                    "genres": "#BengaliCinema",
                    "runtime": "N/A",
                    "rating": "N/A",
                    "votes": "N/A",
                    "poster": b_film.get("poster_url"),
                    "backdrop": b_film.get("poster_url"),
                    "logo": None,
                    "plot": "N/A",
                    "url": film_url
                }
                if not result.get("poster") or not result.get("year"):
                    imdb_fallback = await _search_imdb_fallback(title, year, media_type_hint="movie")
                    if imdb_fallback:
                        if not result.get("poster"):
                            result["poster"] = imdb_fallback.get("poster")
                            result["backdrop"] = result.get("backdrop") or imdb_fallback.get("backdrop")
                        if not result.get("year"):
                            result["year"] = imdb_fallback.get("year")
                        result["imdb_id"] = imdb_fallback.get("imdb_id")
                return result
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"Error in Bengali film fallback: {e}")

    # Final legacy exact-title API retry is retained after the Bengali-film fallback.
    imdb_fallback = await _search_imdb_fallback(title, year, media_type_hint=media_type_hint)
    if imdb_fallback:
        return imdb_fallback

    return None


def _render_poster_canvas(data, backdrop_bytes, poster_bytes, logo_bytes, channel_handle, brand_logo_bytes=None):
    """Render the Cholochhitro Champagne Gold movie-update card using TMDb artwork."""
    if not data:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

        W, H = 1920, 1080
        C = {
            "black": (23, 20, 17, 255),
            "bronze": (64, 51, 34, 255),
            "gold": (198, 166, 106, 255),
            "gold_light": (222, 196, 143, 255),
            "ivory": (245, 240, 232, 255),
            "white": (255, 255, 255, 255),
            "ink": (37, 32, 27, 255),
            "muted": (133, 112, 73, 255),
        }

        def font(size, bold=True):
            paths = (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            )
            for path in paths:
                try:
                    return ImageFont.truetype(path, size)
                except Exception:
                    continue
            return ImageFont.load_default()

        def centered_text(draw, xy, text, used_font, fill, anchor="mm"):
            draw.text(xy, str(text), font=used_font, fill=fill, anchor=anchor)

        def rounded_panel(image, xy, radius, fill, outline=None, width=1):
            layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            d.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
            image.alpha_composite(layer)

        def fit_image(raw, size, radius=0):
            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            img = ImageOps.fit(img, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            if radius:
                mask = Image.new("L", size, 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
                img.putalpha(mask)
            return img

        # Full-bleed TMDb backdrop, subdued so the information remains readable.
        canvas = Image.new("RGBA", (W, H), C["black"])
        if backdrop_bytes:
            try:
                bg = fit_image(backdrop_bytes, (W, H)).filter(ImageFilter.GaussianBlur(10))
                bg = Image.blend(bg, Image.new("RGBA", (W, H), C["black"]), 0.58)
                canvas.alpha_composite(bg)
            except Exception:
                pass

        draw = ImageDraw.Draw(canvas)

        # Main ivory display board and bronze vertical rail.
        rounded_panel(canvas, (505, 62, 1870, 1018), 78, C["ivory"])
        rounded_panel(canvas, (505, 62, 765, 1018), 128, C["gold"])
        rounded_panel(canvas, (650, 62, 1870, 1018), 76, C["ivory"])

        # Soft gold geometric corner details.
        draw = ImageDraw.Draw(canvas)
        for cx, cy, size in ((1780, 160, 118), (1780, 925, 118)):
            for inset in (0, 22, 44):
                box = (cx - size + inset, cy - size + inset, cx + size - inset, cy + size - inset)
                draw.rectangle(box, outline=(190, 160, 99, 150), width=2)
                draw.line((box[0], box[1], box[2], box[3]), fill=(190, 160, 99, 90), width=1)

        # Cholochhitro header branding.
        draw.ellipse((52, 48, 158, 154), fill=C["black"], outline=C["gold"], width=5)
        if brand_logo_bytes:
            try:
                brand_logo = Image.open(io.BytesIO(brand_logo_bytes)).convert("RGBA")
                brand_logo = ImageOps.contain(brand_logo, (88, 88), method=Image.Resampling.LANCZOS)
                circle = Image.new("L", brand_logo.size, 0)
                ImageDraw.Draw(circle).ellipse((0, 0, brand_logo.width - 1, brand_logo.height - 1), fill=255)
                brand_logo.putalpha(circle)
                canvas.alpha_composite(brand_logo, (105 - brand_logo.width // 2, 101 - brand_logo.height // 2))
            except Exception:
                centered_text(draw, (105, 96), "C", font(54), C["gold"])
        else:
            centered_text(draw, (105, 96), "C", font(54), C["gold"])
        centered_text(draw, (185, 101), to_small_caps("CHOLOCHHITRO"), font(35), C["white"], anchor="lm")

        # Left-side About card.
        rounded_panel(canvas, (48, 305, 440, 865), 66, C["ivory"])
        rounded_panel(canvas, (82, 270, 290, 350), 42, C["gold"])
        draw = ImageDraw.Draw(canvas)
        centered_text(draw, (186, 310), "ABOUT", font(34), C["white"])
        plot = str(data.get("plot") or "Discover the story behind this title.")
        max_plot_chars = 330
        if len(plot) > max_plot_chars:
            plot = plot[:max_plot_chars].rsplit(" ", 1)[0].rstrip(" ,.;") + "..."
        about_font = font(23, False)
        x, y, max_width = 88, 385, 305
        words, lines, line = plot.split(), [], ""
        for word in words:
            candidate = (line + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=about_font)[2] <= max_width:
                line = candidate
            else:
                if line:
                    lines.append(line)
                line = word
        if line:
            lines.append(line)
        for line in lines[:9]:
            draw.text((x, y), line, font=about_font, fill=C["ink"])
            y += 34

        year = str(data.get("year") or "N/A")
        runtime_raw = str(data.get("runtime") or "N/A")
        runtime_display = runtime_raw
        try:
            minutes = int(runtime_raw.split()[0])
            runtime_display = f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"
        except Exception:
            pass
        draw.line((88, 760, 400, 760), fill=C["gold"], width=2)
        centered_text(draw, (170, 792), "YEAR", font(17), C["muted"])
        centered_text(draw, (330, 792), "RUNTIME", font(17), C["muted"])
        draw.line((250, 775, 250, 840), fill=C["gold"], width=2)
        centered_text(draw, (170, 827), year, font(24), C["ink"])
        centered_text(draw, (330, 827), runtime_display, font(24), C["ink"])

        # Top navigation pills.
        rounded_panel(canvas, (850, 88, 1760, 158), 38, (37, 31, 43, 255))
        rounded_panel(canvas, (1170, 91, 1430, 155), 34, C["gold"])
        draw = ImageDraw.Draw(canvas)
        centered_text(draw, (1010, 123), "HOME", font(23), C["white"])
        centered_text(draw, (1300, 123), "MOVIE", font(23), C["white"])
        centered_text(draw, (1590, 123), year, font(23), C["white"])
        draw.text((1740, 190), "• RELEASED", font=font(16), fill=C["muted"], anchor="ra")

        # Vertical rail label, rotated to read from bottom to top.
        rail_label = to_small_caps("CHOLOCHHITRO")
        label_layer = Image.new("RGBA", (620, 70), (0, 0, 0, 0))
        label_draw = ImageDraw.Draw(label_layer)
        centered_text(label_draw, (310, 35), rail_label, font(43), C["white"])
        label_layer = label_layer.rotate(90, expand=True, resample=Image.Resampling.BICUBIC)
        canvas.alpha_composite(label_layer, (570, 340))

        # Decorative rail controls.
        draw = ImageDraw.Draw(canvas)
        draw.ellipse((550, 305, 612, 367), fill=(245, 240, 232, 220))
        draw.ellipse((565, 855, 625, 915), outline=C["white"], width=3)
        for idx in range(4):
            draw.rounded_rectangle((535, 790 + idx * 34, 605, 810 + idx * 34), radius=10, fill=C["gold_light"])

        # Main TMDb portrait poster, framed in ivory.
        poster_box = (690, 190, 1205, 900)
        rounded_panel(canvas, poster_box, 42, C["white"])
        if poster_bytes:
            try:
                poster = fit_image(poster_bytes, (495, 690), radius=34)
                canvas.alpha_composite(poster, (700, 200))
            except Exception:
                pass
        else:
            draw = ImageDraw.Draw(canvas)
            centered_text(draw, (947, 545), str(data.get("title") or "MOVIE").upper(), font(38), C["ink"])

        # Right-side title area; use the official TMDb logo when available.
        title_x, title_y = 1240, 245
        title_w, title_h = 570, 145
        rounded_panel(canvas, (title_x, title_y, title_x + title_w, title_y + title_h), 62, C["bronze"])
        logo_placed = False
        if logo_bytes:
            try:
                logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
                logo.thumbnail((title_w - 70, title_h - 35), Image.Resampling.LANCZOS)
                canvas.alpha_composite(logo, (title_x + (title_w - logo.width) // 2, title_y + (title_h - logo.height) // 2))
                logo_placed = True
            except Exception:
                pass
        if not logo_placed:
            title = str(data.get("title") or "UNTITLED").upper()
            title_font = font(39)
            while draw.textbbox((0, 0), title, font=title_font)[2] > title_w - 55 and title_font.size > 23:
                title_font = font(title_font.size - 2)
            centered_text(draw, (title_x + title_w // 2, title_y + title_h // 2), title, title_font, C["white"])

        # Rating pill.
        rating = str(data.get("rating") or "N/A")
        try:
            rating = str(round(float(rating), 1))
        except Exception:
            pass
        rounded_panel(canvas, (1350, 435, 1700, 510), 38, C["gold"])
        centered_text(draw, (1525, 472), f"Rating : {rating}", font(29), C["white"])

        # Up to three real TMDb genres.
        genres_raw = str(data.get("genres") or "")
        genres = [g.strip().lstrip("#") for g in genres_raw.split(",") if g.strip() and g.strip().upper() != "N/A"]
        if not genres:
            genres = ["MOVIE"]
        genre_width = 172
        genre_gap = 18
        total_genre_width = min(len(genres[:3]), 3) * genre_width + (min(len(genres[:3]), 3) - 1) * genre_gap
        genre_start = 1525 - total_genre_width // 2
        for index, genre in enumerate(genres[:3]):
            gx = genre_start + index * (genre_width + genre_gap)
            fill = C["gold"] if index == 1 else (37, 31, 43, 255)
            rounded_panel(canvas, (gx, 545, gx + genre_width, 600), 28, fill)
            genre_font = font(19, False)
            while draw.textbbox((0, 0), genre, font=genre_font)[2] > genre_width - 22 and genre_font.size > 13:
                genre_font = font(genre_font.size - 1, False)
            centered_text(draw, (gx + genre_width // 2, 572), genre, genre_font, C["white"])

        # Brand line above the call-to-action; no legacy BOBFILES text.
        brand = to_small_caps("CHOLOCHHITRO")
        centered_text(draw, (1480, 735), brand, font(30), C["muted"])
        draw.line((1300, 760, 1655, 760), fill=C["gold"], width=2)
        draw.text((1680, 735), "›››››", font=font(42), fill=C["gold"], anchor="lm")

        # Decorative Join Now button (the channel link remains in the Telegram caption/button).
        rounded_panel(canvas, (1290, 805, 1745, 900), 48, C["gold"])
        rounded_panel(canvas, (1310, 812, 1725, 850), 28, C["gold_light"])
        centered_text(draw, (1518, 857), "JOIN NOW", font(48), C["white"])

        # Save generated artwork.
        temp_file = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        output_path = temp_file.name
        temp_file.close()
        canvas.convert("RGB").save(output_path, quality=95, optimize=True)
        return output_path
    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("Error generating Cholochhitro Champagne Gold poster: %s", e)


async def generate_poster_image(data, channel_handle=None):
    if not data:
        return None
    async def _fetch_bytes(session, url):
        if not url:
            return None
        try:
            async with session.get(url) as resp:
                if resp.status == 200:
                    return await resp.read()
        except Exception:
            pass
        return None

    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        backdrop_bytes = await _fetch_bytes(session, data.get('backdrop'))
        poster_bytes = await _fetch_bytes(session, data.get('poster'))
        logo_bytes = await _fetch_bytes(session, data.get('logo'))
        brand_logo_bytes = await _fetch_bytes(session, os.getenv('CHOLOCHHITRO_LOGO_URL', '').strip())

    return await asyncio.to_thread(
        _render_poster_canvas, data, backdrop_bytes, poster_bytes, logo_bytes, channel_handle, brand_logo_bytes
    )

async def get_file_cover(file_name):
    """Generate a full-resolution TMDb cover for Telegram's video_cover field.

    Do not apply Telegram thumbnail constraints here: video_cover is a separate
    photo attachment and supports the original 1920x1080 generated artwork.
    The temporary image is passed directly to send_video(video_cover=...).
    """
    image_path = None
    try:
        import PTN
        from PIL import Image

        parsed = PTN.parse(str(file_name or ""))
        title = (parsed.get("title") or "").strip()
        year = parsed.get("year")
        if not title:
            return None

        query = f"{title} {year}" if year else title
        data = await get_poster(query)
        if not data or not str(data.get('url') or '').startswith('https://www.themoviedb.org/'):
            return None

        image_path = await generate_poster_image(data)
        if not image_path or not os.path.isfile(image_path):
            return None

        # Keep the generated 1920x1080 JPEG intact. The 320x320 / 200 KB
        # limits apply to thumb, not to Telegram's separate video_cover.
        with Image.open(image_path) as cover:
            if cover.format != "JPEG" or cover.width < 1000 or cover.height < 500:
                raise ValueError(f"Unexpected generated cover format/size: {cover.format} {cover.size}")

        result_path = image_path
        image_path = None  # Ownership passes to the caller, which deletes it.
        return result_path
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Could not create generated video cover for %s: %s", file_name, e)
        return None
    finally:
        if image_path:
            try:
                if os.path.exists(image_path):
                    os.remove(image_path)
            except Exception:
                pass


async def is_check_admin(bot, chat_id, user_id):
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in [enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER]
    except:
        return False

async def get_verify_status(user_id):
    verify = temp.VERIFICATIONS.get(user_id)
    if not verify:
        verify = await db.get_verify_status(user_id)
        temp.VERIFICATIONS[user_id] = verify
    return verify

async def update_verify_status(user_id, verify_token="", is_verified=False, link="", expire_time=0):
    current = await get_verify_status(user_id)
    current['verify_token'] = verify_token
    current['is_verified'] = is_verified
    current['link'] = link
    current['expire_time'] = expire_time
    temp.VERIFICATIONS[user_id] = current
    await db.update_verify_status(user_id, current)

    
async def is_premium(user_id, bot):
    if user_id in ADMINS:
        return True
    if not IS_PREMIUM:
        return False
    mp = await db.get_plan(user_id)
    if mp['premium']:
        if mp['expire'] < datetime.now():
            await bot.send_message(user_id, f"⏳ <b>VIP Premium Expired!</b>\n\n<blockquote>👑 Your <b>{mp['plan']}</b> VIP Premium access will expire on <code>{mp['expire'].strftime('%Y.%m.%d %H:%M:%S')}</code>. Please use /plan to renew your subscription and maintain uninterrupted ad-free service!</blockquote>")
            mp['expire'] = ''
            mp['plan'] = ''
            mp['premium'] = False
            await db.update_plan(user_id, mp)
            return False
        return True
    else:
        return False


async def check_premium(bot):
    while True:
        try:
            pr = [i for i in await db.get_premium_users() if i.get('status', {}).get('premium')]
            for p in pr:
                mp = p.get('status') or {}
                expire = mp.get('expire')
                if not expire:
                    continue
                if expire < datetime.now():
                    try:
                        await bot.send_message(
                            p['id'],
                            f"⏳ <b>VIP Premium Expired!</b>\\n\\n<blockquote>👑 Your <b>{mp.get('plan', 'Premium')}</b> VIP Premium access has expired. Please use /plan to renew your subscription.</blockquote>"
                        )
                    except Exception:
                        pass
                    mp['expire'] = ''
                    mp['plan'] = ''
                    mp['premium'] = False
                    await db.update_plan(p['id'], mp)
        except Exception:
            logging.exception("Premium expiry check failed; retrying in 60 seconds.")
            await asyncio.sleep(60)
            continue
        await asyncio.sleep(1200)


async def broadcast_messages(user_id, message, pin):
    try:
        m = await message.copy(chat_id=user_id)
        if pin:
            await m.pin(both_sides=True)
        return "Success"
    except FloodWait as e:
        await asyncio.sleep(e.value)
        return await broadcast_messages(user_id, message, pin)
    except Exception as e:
        await db.delete_user(int(user_id))
        return "Error"

async def groups_broadcast_messages(chat_id, message, pin):
    try:
        k = await message.copy(chat_id=chat_id)
        if pin:
            try:
                await k.pin()
            except:
                pass
        return "Success"
    except FloodWait as e:
        await asyncio.sleep(e.value)
        return await groups_broadcast_messages(chat_id, message, pin)
    except Exception as e:
        await db.delete_chat(chat_id)
        return "Error"

async def get_settings(group_id):
    settings = temp.SETTINGS.get(group_id)
    if not settings:
        settings = await db.get_settings(group_id)
        temp.SETTINGS.update({group_id: settings})
    return settings
    
async def save_group_settings(group_id, key, value):
    current = await get_settings(group_id)
    current.update({key: value})
    temp.SETTINGS.update({group_id: current})
    await db.update_settings(group_id, current)

def get_size(size):
    units = ["Bytes", "KB", "MB", "GB", "TB", "PB", "EB"]
    size = float(size)
    i = 0
    while size >= 1024.0 and i < len(units):
        i += 1
        size /= 1024.0
    return "%.2f %s" % (size, units[i])


async def get_shortlink(url, api, link):
    shortzy = Shortzy(api_key=api, base_site=url)
    link = await shortzy.convert(link)
    return link

def get_readable_time(seconds):
    periods = [('d', 86400), ('h', 3600), ('m', 60), ('s', 1)]
    result = ''
    for period_name, period_seconds in periods:
        if seconds >= period_seconds:
            period_value, seconds = divmod(seconds, period_seconds)
            result += f'{int(period_value)}{period_name}'
    return '-' if result == '' else result

def get_wish():
    time = datetime.now(pytz.timezone(TIME_ZONE))
    now = time.strftime("%H")
    if now < "12":
        status = "🌅 Good morning 🌞"
    elif now < "18":
        status = "🌤️ Good afternoon 🌗"
    else:
        status = "🌙 Good evening 🌘"
    return status
    
async def get_seconds(time_string):
    def extract_value_and_unit(ts):
        value = ""
        unit = ""
        index = 0
        while index < len(ts) and ts[index].isdigit():
            value += ts[index]
            index += 1
        unit = ts[index:]
        if value:
            value = int(value)
        return value, unit
    value, unit = extract_value_and_unit(time_string)
    if unit == 's':
        return value
    elif unit == 'min':
        return value * 60
    elif unit == 'hour':
        return value * 3600
    elif unit == 'day':
        return value * 86400
    elif unit == 'month':
        return value * 86400 * 30
    elif unit == 'year':
        return value * 86400 * 365
    else:
        return 0


async def render_list_page(client, query_or_msg, user_id, list_type="watchlist", page=0, edit=False):
    if list_type == "favorites":
        items = await db.get_favorites(user_id)
        title = "❤️ <b>Your Favorites List</b>"
        empty_text = "💔 <b>Your Favorites list is currently empty!</b>\n\nClick on <b>❤️ Favorites</b> when viewing any file to save it here for quick access later."
        del_cb_prefix = "del_fav"
        page_cb_prefix = "favorites_page"
        clear_cb = "clear_all_favorites"
        clear_text = "🗑️ Clear All Favorites"
    else:
        items = await db.get_watchlist(user_id)
        title = "🔖 <b>Your Watchlist</b>"
        empty_text = "📂 <b>Your Watchlist is currently empty!</b>\n\nClick on <b>🔖 Watchlist</b> when viewing any file to save it here for quick access later."
        del_cb_prefix = "del_watch"
        page_cb_prefix = "watchlist_page"
        clear_cb = "clear_all_watchlist"
        clear_text = "🗑️ Clear All Watchlist"
        
    if not items:
        buttons = [[InlineKeyboardButton("✖️ Close", callback_data="close_data")]]
        if edit:
            return await query_or_msg.edit_message_text(empty_text, reply_markup=InlineKeyboardMarkup(buttons))
        else:
            return await query_or_msg.reply_text(empty_text, reply_markup=InlineKeyboardMarkup(buttons))
    
    total_files = len(items)
    total_pages = (total_files + 9) // 10
    if page >= total_pages:
        page = max(0, total_pages - 1)
        
    start_idx = page * 10
    end_idx = min(start_idx + 10, total_files)
    
    current_ids = items[start_idx:end_idx]
    buttons = []
    from database.ia_filterdb import get_file_details
    
    for f_id in current_ids:
        file_info = await get_file_details(f_id)
        if not file_info:
            buttons.append([
                InlineKeyboardButton("⚠️ [Deleted/Missing File]", callback_data=f"file#{f_id}"),
                InlineKeyboardButton("✖️", callback_data=f"{del_cb_prefix}#{f_id}#list#{page}")
            ])
            continue
        fname = file_info.get('file_name', 'Unknown')
        fsize = get_size(file_info.get('file_size', 0))
        buttons.append([
            InlineKeyboardButton(f"📁 [{fsize}] {fname[:35]}", callback_data=f"file#{f_id}"),
            InlineKeyboardButton("✖️", callback_data=f"{del_cb_prefix}#{f_id}#list#{page}")
        ])
        
    page_buttons = []
    if page > 0:
        page_buttons.append(InlineKeyboardButton("🔙 Back", callback_data=f"{page_cb_prefix}#{page - 1}"))
    page_buttons.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    if end_idx < total_files:
        page_buttons.append(InlineKeyboardButton("⏭️ Next", callback_data=f"{page_cb_prefix}#{page + 1}"))
    if len(page_buttons) > 1:
        buttons.append(page_buttons)
        
    buttons.append([InlineKeyboardButton(clear_text, callback_data=clear_cb)])
    buttons.append([InlineKeyboardButton("✖️ Close", callback_data="close_data")])
    
    text = f"{title} (<b>{total_files} Files</b>)\n\n<blockquote>💡 Click any file below to get it instantly, or click ✖️ to remove it from your list.</blockquote>"
    
    if edit:
        await query_or_msg.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons))
    else:
        await query_or_msg.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons))



async def get_imdb_suggestions(query):
    try:
        from urllib.parse import quote
        import aiohttp
        url = f'https://v3.sg.media-imdb.com/suggestion/x/{quote(query.lower())}.json'
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = []
                    for d in data.get('d', []):
                        if d.get('q') in ['feature', 'TV series', 'TV mini-series', 'TV movie', 'video', 'short', 'TV special', 'TV short', 'documentary']:
                            title = d.get('l')
                            year = d.get('y')
                            if year:
                                title = f"{title} ({year})"
                            results.append({
                                'title': title,
                                'id': d.get('id')
                            })
                    return results
    except Exception as e:
        print(f"IMDb suggest error: {e}")
    return []