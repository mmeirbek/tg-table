import json
from datetime import timedelta

from sqlalchemy import func, select

from database.base import tx
from database.models import Lesson, Replacement, Teacher
from imports import validator
from services import export, schedule
from tests.helpers import import_obj, lessons_10a, logs, make_user, school_days


async def count(model) -> int:
    async with tx() as s:
        return await s.scalar(select(func.count()).select_from(model))


async def test_import_creates_lessons_and_directory(today):
    report, counts = await import_obj(school_days(today))
    assert counts["lessons_saved"] == 4
    assert report.summary["new"] == {"classes": 2, "teachers": 3, "subjects": 3, "rooms": 3}
    assert await count(Teacher) == 3
    async with tx() as s:
        entries = await schedule.class_schedule(s, 1, today, today)
    assert [(e.lesson_number, e.subject, e.teacher, e.room, f"{e.start_time:%H:%M}") for e in entries] == [
        (1, "Mathematics", "John Smith", "204", "08:30"),
        (2, "Chemistry", "Anna Lee", "301", "09:25"),
    ]


async def test_reimporting_the_same_file_changes_nothing_and_notifies_once(today):
    await import_obj(school_days(today))
    await make_user(1, "student", "10A")
    day = {"date": today.isoformat(), "class": "10A", "lessons": lessons_10a(),
           "replacements": [{"lesson_number": 2, "status": "replaced", "new_teacher": "Alex Brown"}]}
    _, first = await import_obj(day)
    _, second = await import_obj(day)
    assert first["replacements_created"] == 1
    assert second["replacements_created"] == 0 and second["replacements_unchanged"] == 1
    assert await count(Lesson) == 4 and await count(Replacement) == 1
    assert len(await logs()) == 1


async def test_a_day_with_lessons_replaces_that_days_lessons(today):
    await import_obj(school_days(today))
    await import_obj({"date": today.isoformat(), "class": "10A", "lessons": lessons_10a()[:1]})
    async with tx() as s:
        assert [e.lesson_number for e in await schedule.class_schedule(s, 1, today, today)] == [1]
        assert len(await schedule.class_schedule(s, 2, today, today)) == 2  # 10B untouched


async def test_replacements_only_day_uses_lessons_in_the_database(today):
    await import_obj(school_days(today))
    _, counts = await import_obj(
        {"date": today.isoformat(), "class": "10b", "replacements": [{"lesson_number": 1, "status": "cancelled"}]}
    )
    assert counts["replacements_created"] == 1
    async with tx() as s:
        e = (await schedule.class_schedule(s, 2, today, today))[0]
    assert e.status == "cancelled"


async def test_replacement_for_a_lesson_not_in_the_database_is_rejected(today):
    await import_obj(school_days(today))
    raw = json.dumps(
        {"date": (today + timedelta(days=1)).isoformat(), "class": "10A",
         "replacements": [{"lesson_number": 1, "status": "cancelled"}]}
    ).encode()
    async with tx() as s:
        report = await validator.validate(s, raw)
    assert any("has no lesson 1 on" in e for e in report.errors)


async def test_lessons_without_times_use_bells_and_fail_without_them(today):
    day = {"date": today.isoformat(), "class": "9A", "lessons": [{"lesson_number": 3, "subject": "Art"}]}
    async with tx() as s:
        report = await validator.validate(s, json.dumps(day).encode())
    assert any("no bell for lesson 3" in e for e in report.errors)

    await import_obj({"bells": [{"lesson_number": 3, "start_time": "10:30", "end_time": "11:15"}], "schedules": [day]})
    async with tx() as s:
        e = (await schedule.class_schedule(s, 1, today, today))[0]
    assert f"{e.start_time:%H:%M}-{e.end_time:%H:%M}" == "10:30-11:15"


async def test_export_imports_back_to_the_same_state(today):
    await import_obj(school_days(today))
    await import_obj({"date": today.isoformat(), "class": "10A",
                      "replacements": [{"lesson_number": 1, "status": "replaced", "new_room": "105", "reason": "Repair"}]})
    async with tx() as s:
        first = await export.export_bundle(s, today, today)
    async with tx() as s:
        report = await validator.validate(s, json.dumps(first).encode())
    assert report.valid, report.errors
    _, counts = await import_obj(first)
    assert counts["replacements_created"] == 0
    async with tx() as s:
        second = await export.export_bundle(s, today, today)
    first.pop("exported_at"), second.pop("exported_at")
    assert first == second
    assert first["schedules"][0]["replacements"] == [
        {"lesson_number": 1, "status": "replaced", "old_subject": "Mathematics", "new_subject": "Mathematics",
         "new_teacher": "John Smith", "new_room": "105", "reason": "Repair"}
    ]


async def test_names_are_matched_case_insensitively(today):
    await import_obj(school_days(today))
    day = {"date": today.isoformat(), "class": "10a", "lessons": [
        {"lesson_number": 1, "start_time": "08:30", "end_time": "09:15", "subject": "mathematics", "teacher": "JOHN  SMITH"}]}
    report, _ = await import_obj(day)
    assert report.summary["new"] == {"classes": 0, "teachers": 0, "subjects": 0, "rooms": 0}
    assert await count(Teacher) == 3
