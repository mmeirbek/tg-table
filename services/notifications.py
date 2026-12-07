"""Notification outbox: rows are written with the change that causes them, then sent.

Writing the row in the same transaction as the replacement means a crash can never lose a
notification, and the unique (user_id, dedupe_key) pair means nobody gets the same one twice.
Delivery is at-least-once only in one narrow case: a crash after Telegram accepted a message
but before its row was marked sent.
"""

import asyncio
import dataclasses
import logging
from datetime import timedelta

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core import timeutil
from database.base import DB_UNAVAILABLE, tx
from database.models import Lesson, NotificationLog, Replacement, User
from services import directory, formatting
from services.schedule import Entry, _entry

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BATCH = 50


# --- enqueueing ----------------------------------------------------------


async def affected_users(session: AsyncSession, class_id: int, teacher_ids: set[int]) -> list[User]:
    """Students of exactly this class and the teachers named; nobody else."""
    conds = [and_(User.role == "student", User.class_id == class_id)]
    if teacher_ids:
        conds.append(and_(User.role == "teacher", User.teacher_id.in_(teacher_ids)))
    q = select(User).where(User.is_active.is_(True), User.language.is_not(None), or_(*conds))
    return list((await session.scalars(q)).unique().all())


async def enqueue(
    session: AsyncSession, user: User, kind: str, dedupe_key: str, text: str, replacement_id: int | None = None
) -> bool:
    """Queue one message; returns False if this user already has this key."""
    stmt = (
        insert(NotificationLog)
        .values(user_id=user.id, kind=kind, dedupe_key=dedupe_key, text=text, replacement_id=replacement_id)
        .on_conflict_do_nothing(constraint="uq_notification_logs_user_key")
        .returning(NotificationLog.id)
    )
    return (await session.execute(stmt)).scalar() is not None


async def enqueue_replacement(session: AsyncSession, repl: Replacement, event: str) -> int:
    """Queue a notice about a replacement being created or revoked. Returns messages queued."""
    if repl.date < timeutil.today():
        return 0
    lesson = await session.scalar(
        select(Lesson).where(
            Lesson.class_id == repl.class_id, Lesson.date == repl.date, Lesson.lesson_number == repl.lesson_number
        )
        # The lesson may have been changed earlier in this session (an import); reload its relations.
        .execution_options(populate_existing=True)
    )
    bells = await directory.bell_map(session)
    changed = _entry(lesson, repl, bells)
    if event == "revoked":
        changed = dataclasses.replace(
            changed,
            subject=changed.old_subject or changed.subject,
            teacher=changed.old_teacher,
            room=changed.old_room,
            status="normal",
            reason=None,
        )
    teacher_ids = {tid for tid in (repl.old_teacher_id, repl.new_teacher_id) if tid}
    queued = 0
    for user in await affected_users(session, repl.class_id, teacher_ids):
        e: Entry = changed
        is_teacher = user.role == "teacher"
        if (
            event == "created"
            and is_teacher
            and repl.status == "replaced"
            and user.teacher_id == repl.old_teacher_id
            and repl.new_teacher_id not in (None, repl.old_teacher_id)
        ):
            e = dataclasses.replace(changed, status="removed")
        lang = user.language
        text = (
            formatting.format_replacement_notice(e, lang, show_class=is_teacher)
            if event == "created"
            else formatting.format_revoked_notice(e, lang, show_class=is_teacher)
        )
        if await enqueue(session, user, "replacement", f"replacement:{repl.id}:{event}", text, repl.id):
            queued += 1
    return queued


# --- delivery ------------------------------------------------------------


async def _still_relevant(session: AsyncSession, row: NotificationLog) -> str | None:
    """Reason to skip a replacement notice whose recipient or replacement changed since queueing."""
    if row.kind != "replacement" or row.replacement_id is None:
        return None
    repl = await session.get(Replacement, row.replacement_id)
    if repl is None:
        return "replacement was deleted"
    if row.dedupe_key.endswith(":created") and repl.revoked_at is not None:
        return "replacement was withdrawn before sending"
    user = row.user
    if user.role == "student" and user.class_id != repl.class_id:
        return "recipient is no longer in this class"
    if user.role == "teacher" and user.teacher_id not in (repl.old_teacher_id, repl.new_teacher_id):
        return "recipient is no longer an affected teacher"
    return None


class NotificationSender:
    def __init__(self, bot: Bot, pause: float = 0.05):
        self.bot = bot
        self.pause = pause  # keeps us under Telegram's ~30 messages/second limit
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    def kick(self) -> None:
        task = asyncio.create_task(self.dispatch_safely())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def dispatch_safely(self) -> None:
        try:
            await self.dispatch_pending()
        except DB_UNAVAILABLE as exc:
            log.warning("Notification dispatch postponed, database unavailable: %s", type(exc).__name__)
        except Exception:
            log.exception("Notification dispatch failed")

    async def dispatch_pending(self) -> int:
        """Send every due pending notification. Returns the number sent."""
        sent = 0
        async with self._lock:
            while True:
                async with tx() as session:
                    rows = (
                        await session.scalars(
                            select(NotificationLog)
                            .where(
                                NotificationLog.status == "pending",
                                NotificationLog.next_attempt_at <= timeutil.now(),
                            )
                            .order_by(NotificationLog.id)
                            .limit(BATCH)
                        )
                    ).unique().all()
                    skips = {row.id: await _still_relevant(session, row) for row in rows}
                if not rows:
                    return sent
                for row in rows:
                    if skips[row.id]:
                        await self._finish(row.id, status="skipped", error=skips[row.id])
                        continue
                    if await self._send_one(row):
                        sent += 1
                    await asyncio.sleep(self.pause)

    async def _send_one(self, row: NotificationLog) -> bool:
        try:
            for part in formatting.split_message(row.text):
                await self.bot.send_message(row.user.telegram_id, part)
        except TelegramRetryAfter as exc:
            await self._retry(row, f"rate limited: retry after {exc.retry_after}s", exc.retry_after)
        except TelegramForbiddenError as exc:
            log.info("User %s blocked the bot; notifications stopped", row.user_id)
            await self._finish(row.id, status="blocked", error=exc.message)
            async with tx() as session:
                await session.execute(update(User).where(User.id == row.user_id).values(is_active=False))
        except TelegramBadRequest as exc:
            log.warning("Telegram rejected notification %s: %s", row.id, exc.message)
            await self._finish(row.id, status="failed", error=exc.message)
        except Exception as exc:  # network errors, Telegram 5xx, anything unexpected
            log.warning("Sending notification %s failed: %s", row.id, exc)
            await self._retry(row, f"{type(exc).__name__}: {exc}", 30 * 2**row.attempts)
        else:
            await self._finish(row.id, status="sent", error=None)
            return True
        return False

    async def _finish(self, row_id: int, *, status: str, error: str | None) -> None:
        values = {"status": status, "error": error, "attempts": NotificationLog.attempts + 1}
        if status == "sent":
            values["sent_at"] = timeutil.now()
        async with tx() as session:
            await session.execute(update(NotificationLog).where(NotificationLog.id == row_id).values(**values))

    async def _retry(self, row: NotificationLog, error: str, delay_seconds: float) -> None:
        attempts = row.attempts + 1
        values: dict = {"attempts": attempts, "error": error[:1000]}
        if attempts >= MAX_ATTEMPTS:
            values["status"] = "failed"
        else:
            values["next_attempt_at"] = timeutil.now() + timedelta(seconds=delay_seconds)
        async with tx() as session:
            await session.execute(update(NotificationLog).where(NotificationLog.id == row.id).values(**values))


_sender: NotificationSender | None = None


def set_sender(sender: NotificationSender | None) -> None:
    global _sender
    _sender = sender


def get_sender() -> NotificationSender | None:
    return _sender


def kick() -> None:
    """Start sending queued notifications now (after the transaction that queued them committed)."""
    if _sender is not None:
        _sender.kick()
