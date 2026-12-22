import asyncio
import logging
from pyrogram import Client, filters, enums
from info import INDEX_CHANNELS, INDEX_EXTENSIONS
from database.ia_filterdb import save_files, clean_file_name

logger = logging.getLogger(__name__)
media_filter = filters.document | filters.video
index_queue = asyncio.Queue()
worker_task = None


async def _automatic_index_worker():
    while True:
        first = await index_queue.get()
        batch = [first]
        try:
            while len(batch) < 50:
                try:
                    batch.append(await asyncio.wait_for(index_queue.get(), timeout=0.4))
                except asyncio.TimeoutError:
                    break

            statuses = await save_files([item[1] for item in batch])
            for (message, _), status in zip(batch, statuses):
                if status == 'err':
                    logger.error("Automatic indexing failed for channel message %s", message.id)
        except Exception:
            logger.exception("Automatic indexing batch failed")
        finally:
            for _ in batch:
                index_queue.task_done()


@Client.on_message(filters.chat(INDEX_CHANNELS) & media_filter)
async def media(bot, message):
    """Queue new channel media for batched database insertion."""
    global worker_task
    media_item = getattr(message, message.media.value, None)
    if not media_item or not str(media_item.file_name or "").lower().endswith(tuple(INDEX_EXTENSIONS)):
        return
    # Replace promotional/source captions only in configured indexing channels.
    clean_caption = clean_file_name(media_item.file_name)[:1024]
    try:
        if message.caption != clean_caption:
            await message.edit_caption(
                caption=clean_caption,
                parse_mode=enums.ParseMode.DISABLED
            )
    except Exception:
        logger.warning(
            "Could not clean caption for indexed channel message %s; continuing indexing.",
            message.id,
            exc_info=True
        )
    media_item.caption = clean_file_name(media_item.file_name)
    await index_queue.put((message, media_item))
    if worker_task is None or worker_task.done():
        worker_task = asyncio.create_task(_automatic_index_worker())
