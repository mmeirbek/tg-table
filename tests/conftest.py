"""Tests run against a real, throwaway PostgreSQL database named by TEST_DATABASE_URL.

scripts/test.sh starts one in Docker; never point this at a database with real data:
every test empties all tables.
"""

import os
from datetime import datetime, timedelta

import pytest
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
from sqlalchemy import text

os.environ.setdefault("BOT_TOKEN", "42:TEST-TOKEN")
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "test-password-123")
TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://tgtable@127.0.0.1:55432/tgtable_test")
os.environ["DATABASE_URL"] = TEST_DB

from bot.setup import create_bot, create_dispatcher  # noqa: E402
from core import timeutil  # noqa: E402
from database import base as db  # noqa: E402
from database.migrate import run_migrations  # noqa: E402
from services import notifications  # noqa: E402

TABLES = "notification_logs, replacements, lessons, users, bells, rooms, subjects, teachers, classes"


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    async def reset():
        engine = create_async_engine(TEST_DB)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    run_migrations(TEST_DB)  # the real migrations, exactly as production runs them
    yield


@pytest.fixture(scope="session")
async def engine(migrated_db):
    eng = db.init_engine(TEST_DB)
    yield eng
    await db.dispose_engine()


@pytest.fixture(autouse=True)
async def clean(engine):
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    notifications.set_sender(None)
    yield


# --- fake Telegram ---------------------------------------------------------


class FakeTelegram(BaseSession):
    """Records every Bot API call instead of sending it; can be told to fail for a chat."""

    def __init__(self):
        super().__init__()
        self.calls: list = []
        self.fail_for: dict[int, callable] = {}

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        chat_id = getattr(method, "chat_id", None)
        if chat_id in self.fail_for:
            raise self.fail_for[chat_id](method)
        if method.__returning__ is bool:
            return True
        if method.__returning__ is Message or "Message" in str(method.__returning__):
            return Message(
                message_id=len(self.calls),
                date=datetime.now(),
                chat=Chat(id=chat_id or 1, type="private"),
                text=getattr(method, "text", None),
            )
        return True

    async def stream_content(self, *args, **kwargs):
        raise NotImplementedError

    async def close(self):
        pass

    def sent(self, chat_id: int | None = None) -> list[str]:
        return [
            c.text
            for c in self.calls
            if type(c).__name__ in ("SendMessage", "EditMessageText") and (chat_id is None or c.chat_id == chat_id)
        ]

    def sent_messages(self, chat_id: int | None = None) -> list:
        return [c for c in self.calls if type(c).__name__ == "SendMessage" and (chat_id is None or c.chat_id == chat_id)]


@pytest.fixture
def telegram():
    return FakeTelegram()


@pytest.fixture
def bot(telegram):
    return create_bot("42:TEST-TOKEN", session=telegram)


class BotDriver:
    """Feeds real updates through the real dispatcher."""

    def __init__(self, bot):
        self.bot = bot
        self.dp = create_dispatcher()
        self.update_id = 0

    def _user(self, uid: int) -> TgUser:
        return TgUser(id=uid, is_bot=False, first_name=f"User{uid}", username=f"user{uid}")

    async def send(self, uid: int, text: str) -> None:
        self.update_id += 1
        msg = Message(
            message_id=self.update_id,
            date=datetime.now(),
            chat=Chat(id=uid, type="private"),
            from_user=self._user(uid),
            text=text,
            entities=[{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else None,
        )
        await self.dp.feed_update(self.bot, Update(update_id=self.update_id, message=msg))

    async def press(self, uid: int, data: str) -> None:
        self.update_id += 1
        query = CallbackQuery(
            id=str(self.update_id),
            from_user=self._user(uid),
            chat_instance="ci",
            data=data,
            message=Message(message_id=1, date=datetime.now(), chat=Chat(id=uid, type="private"), text="x"),
        )
        await self.dp.feed_update(self.bot, Update(update_id=self.update_id, callback_query=query))


@pytest.fixture
def driver(bot):
    return BotDriver(bot)


# --- data helpers ------------------------------------------------------------


@pytest.fixture
def today():
    return timeutil.today()


def next_weekday(start, weekday: int):
    return start + timedelta(days=(weekday - start.weekday()) % 7 or 7)
