import asyncio
import re

from pyrogram import Client, filters, enums

_LINK_RE = re.compile(r"https?://|www\\.|t\\.me/|telegram\\.me/|\\b[a-z0-9-]+\\.(?:com|net|org|in|io|co|me)\\b", re.I)


def _contains_link(message):
    text = message.text or message.caption or ""
    entities = message.entities or message.caption_entities or []
    if any(entity.type in (enums.MessageEntityType.URL, enums.MessageEntityType.TEXT_LINK) for entity in entities):
        return True
    return bool(_LINK_RE.search(text))


@Client.on_message(filters.group & filters.incoming, group=-3)
async def remove_non_admin_links(client, message):
    if not message.from_user or message.from_user.is_bot or not _contains_link(message):
        return
    try:
        member = await client.get_chat_member(message.chat.id, message.from_user.id)
    except Exception:
        # Fail closed if the sender's administrator status cannot be verified.
        return
    if member.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER):
        return
    try:
        await message.delete()
    except Exception:
        return
    try:
        warning = await client.send_message(
            chat_id=message.chat.id,
            text=(
                "⚠️ <b>Link Sharing Not Allowed</b>\\n\\n"
                f"{message.from_user.mention}, only group administrators may share links. Your message was removed."
            ),
            parse_mode=enums.ParseMode.HTML
        )
    except Exception:
        return

    async def delete_warning():
        await asyncio.sleep(300)
        try:
            await warning.delete()
        except Exception:
            pass

    asyncio.create_task(delete_warning())
