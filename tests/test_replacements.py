from datetime import timedelta

import pytest
from sqlalchemy import select

from core.errors import ServiceError
from database.base import tx
from database.models import Lesson, Room, Subject, Teacher, User
from services import replacements, schedule
from tests.helpers import import_obj, logs, make_user, recipients, school_days


async def ids(model, name):
    field = Teacher.full_name if model is Teacher else model.name
    async with tx() as s:
        return (await s.scalar(select(model).where(field == name))).id


@pytest.fixture
async def school(today):
    await import_obj(school_days(today))
    await import_obj({"date": (today + timedelta(days=1)).isoformat(), "class": "10A",
                      "lessons": school_days(today)[0]["lessons"]})
    await make_user(101, "student", "10A")
    await make_user(102, "student", "10A", lang="kk")
    await make_user(201, "student", "10B")  # other class
    await make_user(301, "teacher", "Anna Lee")  # loses the lesson
    await make_user(302, "teacher", "John Smith")  # unrelated teacher
    await make_user(303, "teacher", "Mark Twain")  # takes over
    async with tx() as s:
        u = User(telegram_id=999, language="ru", role="student", class_id=1, is_active=False)
        s.add(u)


async def replace(today, **kw):
    async with tx() as s:
        return await replacements.create_replacement(s, class_id=1, day=today, lesson_number=2, **kw)


async def test_only_the_class_and_both_teachers_are_notified(school, today):
    await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Mark Twain"))
    assert await recipients() == {101, 102, 301, 303}


async def test_messages_are_in_each_users_language_and_role(school, today):
    await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Mark Twain"), reason="Sick")
    by_user = {n.user.telegram_id: n.text for n in await logs()}
    assert "Изменение в расписании" in by_user[101] and "Mark Twain" in by_user[101] and "Sick" in by_user[101]
    assert "Кестеде өзгеріс" in by_user[102]
    assert "передан другому учителю" in by_user[301] and "10A" in by_user[301]
    assert "ЗАМЕНА" in by_user[303] and "10A" in by_user[303]


async def test_room_change_notifies_the_teacher_who_keeps_the_lesson(school, today):
    await replace(today, status="replaced", new_room_id=await ids(Room, "110"))
    assert await recipients() == {101, 102, 301}


async def test_same_replacement_twice_creates_nothing_new(school, today):
    teacher = await ids(Teacher, "Mark Twain")
    _, created1 = await replace(today, status="replaced", new_teacher_id=teacher)
    _, created2 = await replace(today, status="replaced", new_teacher_id=teacher)
    assert (created1, created2) == (True, False)
    assert len(await logs()) == 4


async def test_a_new_replacement_supersedes_the_old_one(school, today):
    first, _ = await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Mark Twain"))
    second, _ = await replace(today, status="cancelled")
    async with tx() as s:
        active = await replacements.list_replacements(s, today, today, include_revoked=False)
        entries = await schedule.class_schedule(s, 1, today, today)
    assert [r.id for r in active] == [second.id]
    assert entries[1].status == "cancelled"


async def test_revoking_restores_the_lesson_and_tells_the_same_people(school, today):
    repl, _ = await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Mark Twain"))
    async with tx() as s:
        await replacements.revoke_replacement(s, repl.id)
        entries = await schedule.class_schedule(s, 1, today, today)
    assert entries[1].status == "normal" and entries[1].teacher == "Anna Lee"
    assert await recipients() == {101, 102, 301, 303}
    revoked = [n for n in await logs() if n.dedupe_key.endswith(":revoked")]
    assert len(revoked) == 4 and "Anna Lee" in revoked[0].text
    async with tx() as s:
        with pytest.raises(ServiceError):
            await replacements.revoke_replacement(s, repl.id)


async def test_past_replacements_notify_nobody(school, today):
    async with tx() as s:
        s.add(Lesson(class_id=1, date=today - timedelta(days=1), lesson_number=2,
                     start_time=(await s.get(Lesson, 2)).start_time, end_time=(await s.get(Lesson, 2)).end_time,
                     subject_id=await ids(Subject, "Chemistry")))
    async with tx() as s:
        await replacements.create_replacement(s, class_id=1, day=today - timedelta(days=1), lesson_number=2, status="cancelled")
    assert await logs() == []


async def test_a_replacement_must_change_something(school, today):
    with pytest.raises(ServiceError, match="must change"):
        await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Anna Lee"))


async def test_teacher_views(school, today):
    await replace(today, status="replaced", new_teacher_id=await ids(Teacher, "Mark Twain"))
    async with tx() as s:
        anna = await schedule.teacher_schedule(s, await ids(Teacher, "Anna Lee"), today, today)
        mark = await schedule.teacher_schedule(s, await ids(Teacher, "Mark Twain"), today, today)
    # Anna teaches chemistry in 10B as usual and lost 10A's lesson 2.
    assert [(e.class_name, e.lesson_number, e.status) for e in anna] == [("10A", 2, "removed"), ("10B", 2, "normal")]
    # Mark has his own 10B history lesson plus 10A's lesson 2.
    assert [(e.class_name, e.lesson_number, e.status) for e in mark] == [("10B", 1, "normal"), ("10A", 2, "replaced")]
