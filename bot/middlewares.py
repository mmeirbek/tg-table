import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from core.i18n import t
from database.base import DB_UNAVAILABLE, tx
from services import users

log = logging.getLogger(__name__)


class DbSessionMiddleware(BaseMiddleware):
    """Gives each handler a transaction and the sender's user row; answers politely if the DB is down."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        try:
            async with tx() as session:
                data["session"] = session
                data["user"] = await users.get_by_telegram_id(session, tg_user.id) if tg_user else None
                return await handler(event, data)
        except DB_UNAVAILABLE as exc:
            log.error("Database unavailable while handling an update: %s", type(exc).__name__)
            user = data.get("user")
            text = t("db_unavailable", user.language if user else None)
            try:
                if isinstance(event, Message):
                    await event.answer(text)
                elif isinstance(event, CallbackQuery):
                    await event.answer(text, show_alert=True)
            except Exception:
                log.warning("Could not tell the user that the database is unavailable")
            return None
