import logging
logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()],
    force=True
)
logging.getLogger('pyrogram').setLevel(logging.INFO)
logging.getLogger('aiohttp').setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

import os
import time
import asyncio
try:
    import uvloop
    ul = True
except ImportError:
    ul = False
    pass

from pyrogram import types, Client, StopPropagation
import button_style  # Apply mini-caps to every inline and reply keyboard button
from pyrogram.handlers import MessageHandler, CallbackQueryHandler, ErrorHandler
from pyrogram.errors import FloodWait
from aiohttp import web
from typing import Union, Optional, AsyncGenerator

from web import web_app
from info import URL, INDEX_CHANNELS, SUPPORT_GROUP, LOG_CHANNEL, API_ID, DATA_DATABASE_URL, API_HASH, BOT_TOKEN, PORT, BIN_CHANNEL, ADMINS, SECOND_FILES_DATABASE_URL, FILES_DATABASE_URL, FORCE_SUB_CHANNELS, REQUEST_FORCE_SUB_CHANNEL, AUTO_FILTER, PM_SEARCH
from utils import temp, get_readable_time, check_premium
from database.users_chats_db import db
from database.ia_filterdb import setup_database

if ul:
    uvloop.install()

class Bot(Client):
    def __init__(self):
        super().__init__(
            name='Auto_Filter_Bot',
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            workers=32,
            plugins={"root": "plugins"}
        )
        self.listeners = {}
        self._repair_mode_cache = False
        self._repair_mode_checked = 0
        self.add_handler(ErrorHandler(self._error_handler))
        self.add_handler(MessageHandler(self._repair_mode_message_handler), group=-2)
        self.add_handler(CallbackQueryHandler(self._repair_mode_cb_handler), group=-2)
        self.add_handler(MessageHandler(self._listener_handler), group=-1)

    async def _error_handler(self, client, exception, handler, update, users, chats):
        update_type = type(update).__name__ if update is not None else "Unknown"
        handler_type = type(handler).__name__ if handler is not None else "Unknown"
        logger.error(
            "Unhandled update error | update=%s | handler=%s",
            update_type,
            handler_type,
            exc_info=(type(exception), exception, exception.__traceback__)
        )

    async def _is_repair_mode(self):
        # Cache briefly so MongoDB outages do not stall every incoming update.
        now = time.monotonic()
        if now - self._repair_mode_checked < 10:
            return self._repair_mode_cache
        try:
            self._repair_mode_cache = await asyncio.wait_for(db.get_repair_mode(), timeout=5)
        except Exception:
            logger.warning("Could not read repair-mode setting from MongoDB; using cached value.", exc_info=True)
        self._repair_mode_checked = now
        return self._repair_mode_cache

    async def _repair_mode_message_handler(self, client: Client, message: types.Message):
        if await self._is_repair_mode():
            if message.from_user and message.from_user.id in ADMINS:
                return
            await message.reply("🛠️ <b>System Under Maintenance!</b>\\n\\n<blockquote>⚙️ Our bot is currently undergoing scheduled maintenance or repair mode. We will be back online shortly!</blockquote>")
            raise StopPropagation

    async def _repair_mode_cb_handler(self, client: Client, query: types.CallbackQuery):
        if await self._is_repair_mode():
            if query.from_user and query.from_user.id in ADMINS:
                return
            await query.answer("🛠️ System Under Maintenance! Our bot is currently undergoing scheduled repairs.", show_alert=True)
            raise StopPropagation

    async def _listener_handler(self, client: Client, message: types.Message):
        if not message.chat or not message.from_user:
            return
        
        listener_id = (message.chat.id, message.from_user.id)
        if listener_id in self.listeners:
            future = self.listeners[listener_id]
            if not future.done():
                future.set_result(message)
            raise StopPropagation

    async def listen(self, chat_id: int, user_id: int, timeout: int = 60) -> Optional[types.Message]:
        future = asyncio.get_event_loop().create_future()
        listener_id = (chat_id, user_id)
        
        if listener_id in self.listeners:
            old_future = self.listeners[listener_id]
            if not old_future.done():
                old_future.cancel()
                
        self.listeners[listener_id] = future
        
        try:
            message = await asyncio.wait_for(future, timeout)
            return message
        except asyncio.TimeoutError:
            return None
        finally:
            self.listeners.pop(listener_id, None)

    async def start(self, **kwargs):
        logger.info('Setting up your database, please wait a moment...')
        await setup_database()
        logger.info('Successfully setup the database!, Now starting the bot...')
        await super().start()
        temp.START_TIME = time.time()
        b_users, b_chats = await db.get_banned()
        temp.BANNED_USERS = b_users
        temp.BANNED_CHATS = b_chats

        if os.path.exists('restart.txt'):
            with open("restart.txt") as file:
                chat_id, msg_id = map(int, file)
            try:
                await self.edit_message_text(chat_id=chat_id, message_id=msg_id, text="✅ <b>Bot Restarted Successfully!</b>\n\n<blockquote>🚀 All modules and plugins reloaded cleanly.</blockquote>")
            except:
                pass
            os.remove('restart.txt')

        temp.BOT = self
        me = await self.get_me()
        temp.ME = me.id
        temp.U_NAME = me.username
        temp.B_NAME = me.first_name
        
        app = web.AppRunner(web_app)
        await app.setup()
        await web.TCPSite(app, "0.0.0.0", PORT).start()

        asyncio.create_task(check_premium(self))
        try:
            await self.send_message(chat_id=LOG_CHANNEL, text=f"<b>{me.mention} Restarted! 🤖</b>")
        except Exception:
            # A broken/misconfigured log channel must not take the whole bot offline.
            logger.exception(
                "Could not send startup notification to LOG_CHANNEL=%s; "
                "continuing without the log-channel notification.",
                LOG_CHANNEL
            )
        txt = f"Bot [@{me.username}] started..!"
        if URL:
            txt = f"Bot [@{me.username}] and webapp [{URL}] is started..!"
        logger.info(txt)

    async def stop(self, **kwargs):
        await super().stop()
        logger.info("Bot Stopped! Bye...")

    async def iter_messages(self: Client, chat_id: Union[int, str], limit: int, offset: int = 0) -> Optional[AsyncGenerator[types.Message, None]]:
        current = offset
        while True:
            new_diff = min(200, limit - current)
            if new_diff <= 0:
                return
            messages = await self.get_messages(chat_id, list(range(current, current+new_diff+1)))
            for message in messages:
                yield message
                current += 1

if __name__ == "__main__":
    try:
        app = Bot()
        app.run()
    except Exception:
        logger.exception("Fatal bot startup/runtime failure")
        raise