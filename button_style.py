"""Apply the bot-wide small-caps style to Telegram keyboard button labels."""

import re
from pyrogram.types import InlineKeyboardButton, KeyboardButton

_SMALL_CAPS = str.maketrans({
    "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ",
    "f": "ꜰ", "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ",
    "k": "ᴋ", "l": "ʟ", "m": "ᴍ", "n": "ɴ", "o": "ᴏ",
    "p": "ᴘ", "q": "ǫ", "r": "ʀ", "s": "ꜱ", "t": "ᴛ",
    "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "ˣ", "y": "ʏ",
    "z": "ᴢ",
})


def mini_caps(value):
    """Convert Latin letters to Unicode small caps, preserving symbols and digits."""
    if not isinstance(value, str):
        return value
    return value.translate(_SMALL_CAPS)


def _patch_button_class(button_class):
    original_init = button_class.__init__
    if getattr(original_init, "_nova_mini_caps", False):
        return

    def styled_init(self, *args, **kwargs):
        if args:
            args = (mini_caps(args[0]),) + args[1:]
        elif "text" in kwargs:
            kwargs["text"] = mini_caps(kwargs["text"])
        return original_init(self, *args, **kwargs)

    styled_init._nova_mini_caps = True
    button_class.__init__ = styled_init


_patch_button_class(InlineKeyboardButton)
_patch_button_class(KeyboardButton)
