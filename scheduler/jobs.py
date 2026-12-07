"""Evening reminders (Sunday–Thursday) and the notification outbox loop."""

import logging
from datetime import date, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import timeutil
from core.config import get_settings
from database.base import DB_UNAVAILABLE, tx
from database.models import User
from services import formatting, notifications, schedule

log = logging.getLogger(__name__)

REMINDER_DAYS = "sun,mon,tue,wed,thu"
REMINDER_WEEKDAYS = {6, 0, 1, 2, 3}  # Python weekday() numbers of the same days


async def queue_reminders(session: AsyncSession, target: date) -> int:
    """Queue tomorrow's lessons and homework for everyone who wants reminders. Returns messages queued."""
    q = select(User).where(
        User.reminders_enabled.is_(True), User.is_active.is_(True), User.language.is_not(None)
    )
    recipients = [u for u in (await session.scalars(q)).unique().all() if u.is_registered]
    cache: dict[tuple[str, int], list] = {}
    queued = 0
    for user in recipients:
        key = (user.role, user.class_id or user.teacher_id)
        if key not in cache:
            cache[key] = await schedule.schedule_for_user(session, user, target, target)
        entries = cache[key]
        if not entries or all(e.status in ("cancelled", "removed") for e in entries):
            continue
        text = formatting.format_reminder(target, entries, user.language, show_class=user.role == "teacher")
        if await notifications.enqueue(session, user, "reminder", f"reminder:{target.isoformat()}", text):
            queued += 1
    return queued


async def send_evening_reminders() -> None:
    target = timeutil.today() + timedelta(days=1)
    try:
        async with tx() as session:
            queued = await queue_reminders(session, target)
        log.info("Queued %d reminders for %s", queued, target)
    except DB_UNAVAILABLE as exc:
        log.error("Reminders for %s not queued, database unavailable: %s", target, type(exc).__name__)
        return
    notifications.kick()


async def dispatch_outbox() -> None:
    sender = notifications.get_sender()
    if sender is not None:
        await sender.dispatch_safely()


def reminder_due_now(now: datetime) -> bool:
    """True between the reminder time and midnight on a reminder day: used to catch up after a restart."""
    s = get_settings()
    start = now.replace(hour=s.reminder_hour, minute=s.reminder_minute, second=0, microsecond=0)
    return now.weekday() in REMINDER_WEEKDAYS and now >= start


def create_scheduler() -> AsyncIOScheduler:
    s = get_settings()
    scheduler = AsyncIOScheduler(timezone=s.tz)
    scheduler.add_job(
        send_evening_reminders,
        CronTrigger(day_of_week=REMINDER_DAYS, hour=s.reminder_hour, minute=s.reminder_minute, timezone=s.tz),
        id="evening_reminders",
        coalesce=True,
        misfire_grace_time=3 * 3600,
        replace_existing=True,
    )
    scheduler.add_job(
        dispatch_outbox,
        IntervalTrigger(seconds=30, timezone=s.tz),
        id="dispatch_outbox",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    return scheduler
