from datetime import datetime, timedelta

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import update

from core import timeutil
from database.base import tx
from database.models import NotificationLog, Teacher, User
from scheduler import jobs
from services import replacements
from services.notifications import NotificationSender
from tests.helpers import import_obj, logs, make_user, school_days


@pytest.fixture
async def queued(today):
    """Two 10A students with a queued replacement notice each."""
    await import_obj(school_days(today))
    await make_user(101, "student", "10A")
    await make_user(102, "student", "10A")
    async with tx() as s:
        await replacements.create_replacement(s, class_id=1, day=today, lesson_number=1, status="cancelled")


async def statuses() -> dict[int, str]:
    return {n.user.telegram_id: n.status for n in await logs()}


async def test_dispatch_sends_each_message_once(queued, bot, telegram):
    sender = NotificationSender(bot, pause=0)
    assert await sender.dispatch_pending() == 2
    assert await sender.dispatch_pending() == 0
    assert len(telegram.sent_messages(101)) == 1 and len(telegram.sent_messages(102)) == 1
    assert await statuses() == {101: "sent", 102: "sent"}
    assert "УРОК ОТМЕНЁН" in telegram.sent_messages(101)[0].text


async def test_blocked_bot_marks_the_user_inactive_and_others_still_get_it(queued, bot, telegram):
    telegram.fail_for[101] = lambda m: TelegramForbiddenError(m, "Forbidden: bot was blocked by the user")
    await NotificationSender(bot, pause=0).dispatch_pending()
    assert await statuses() == {101: "blocked", 102: "sent"}
    async with tx() as s:
        assert (await s.get(User, 1)).is_active is False


async def test_rate_limit_keeps_the_message_queued_for_later(queued, bot, telegram):
    telegram.fail_for[101] = lambda m: TelegramRetryAfter(m, "Too Many Requests", retry_after=40)
    await NotificationSender(bot, pause=0).dispatch_pending()
    row = next(n for n in await logs() if n.user.telegram_id == 101)
    assert row.status == "pending" and row.attempts == 1
    assert row.next_attempt_at > timeutil.now() + timedelta(seconds=30)


async def test_network_errors_retry_then_give_up(queued, bot, telegram):
    telegram.fail_for[101] = lambda m: OSError("network down")
    sender = NotificationSender(bot, pause=0)
    for _ in range(5):
        await sender.dispatch_pending()
        async with tx() as s:  # pretend the back-off has passed
            await s.execute(update(NotificationLog).values(next_attempt_at=datetime.now(timeutil.now().tzinfo)))
    row = next(n for n in await logs() if n.user.telegram_id == 101)
    assert row.status == "failed" and row.attempts == 5 and "network down" in row.error


async def test_bad_request_fails_without_retry(queued, bot, telegram):
    telegram.fail_for[101] = lambda m: TelegramBadRequest(m, "Bad Request: chat not found")
    await NotificationSender(bot, pause=0).dispatch_pending()
    assert (await statuses())[101] == "failed"


async def test_user_who_moved_class_before_sending_is_skipped(queued, bot, telegram):
    async with tx() as s:
        await s.execute(update(User).where(User.telegram_id == 101).values(class_id=2))
    await NotificationSender(bot, pause=0).dispatch_pending()
    assert await statuses() == {101: "skipped", 102: "sent"}
    assert telegram.sent_messages(101) == []


async def test_withdrawn_replacement_is_not_announced_as_new(queued, bot, telegram):
    async with tx() as s:
        await replacements.revoke_replacement(s, 1)
    await NotificationSender(bot, pause=0).dispatch_pending()
    texts = telegram.sent(101)
    assert len(texts) == 1 and "Замена отменена" in texts[0]


# --- evening reminders ------------------------------------------------------


@pytest.fixture
async def tomorrow_school(today):
    tomorrow = today + timedelta(days=1)
    await import_obj(school_days(tomorrow))
    await make_user(101, "student", "10A")
    await make_user(102, "student", "10A", reminders=False)
    await make_user(201, "student", "10B", lang="en")
    await make_user(301, "teacher", "Anna Lee", lang="kk")
    return tomorrow


async def test_reminders_carry_lessons_and_homework_for_those_who_want_them(tomorrow_school):
    async with tx() as s:
        assert await jobs.queue_reminders(s, tomorrow_school) == 3
    texts = {n.user.telegram_id: n.text for n in await logs()}
    assert set(texts) == {101, 201, 301}
    assert "Уроки на завтра" in texts[101] and "Exercise 5" in texts[101] and "Mathematics" in texts[101]
    assert "History" not in texts[101]
    assert "No homework listed" in texts[201]
    assert "10A" in texts[301] and "10B" in texts[301]


async def test_reminders_are_not_queued_twice(tomorrow_school):
    async with tx() as s:
        await jobs.queue_reminders(s, tomorrow_school)
    async with tx() as s:
        assert await jobs.queue_reminders(s, tomorrow_school) == 0
    assert len(await logs()) == 3


async def test_no_reminder_when_there_are_no_lessons(tomorrow_school):
    async with tx() as s:
        assert await jobs.queue_reminders(s, tomorrow_school + timedelta(days=1)) == 0


async def test_teacher_whose_only_lesson_was_reassigned_gets_no_reminder(tomorrow_school):
    async with tx() as s:
        mark = (await s.get(Teacher, 3)).id
        for cls in (1, 2):
            await replacements.create_replacement(
                s, class_id=cls, day=tomorrow_school, lesson_number=2, status="replaced", new_teacher_id=mark, notify=False
            )
    async with tx() as s:
        await jobs.queue_reminders(s, tomorrow_school)
    assert 301 not in {n.user.telegram_id for n in await logs()}


def test_reminders_run_sunday_to_thursday_at_21_in_aqtau():
    from zoneinfo import ZoneInfo

    scheduler = jobs.create_scheduler()
    trigger = scheduler.get_job("evening_reminders").trigger
    aqtau = ZoneInfo("Asia/Aqtau")
    start = datetime(2026, 12, 4, 12, 0, tzinfo=aqtau)  # a Friday
    fires = []
    for _ in range(6):
        start = trigger.get_next_fire_time(None, start)
        fires.append(start)
        start += timedelta(minutes=1)
    assert [f.strftime("%a %H:%M") for f in fires] == [
        "Sun 21:00", "Mon 21:00", "Tue 21:00", "Wed 21:00", "Thu 21:00", "Sun 21:00"
    ]
    assert all(f.utcoffset() == timedelta(hours=5) for f in fires)


@pytest.mark.parametrize(
    ("moment", "due"),
    [
        (datetime(2026, 12, 6, 21, 30), True),  # Sunday evening
        (datetime(2026, 12, 10, 22, 0), True),  # Thursday
        (datetime(2026, 12, 10, 20, 59), False),
        (datetime(2026, 12, 11, 21, 30), False),  # Friday
        (datetime(2026, 12, 12, 21, 30), False),  # Saturday
    ],
)
def test_catch_up_after_restart_only_on_reminder_evenings(moment, due):
    from zoneinfo import ZoneInfo

    assert jobs.reminder_due_now(moment.replace(tzinfo=ZoneInfo("Asia/Aqtau"))) is due
