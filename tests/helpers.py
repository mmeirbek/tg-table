import json

from sqlalchemy import select

from database.base import tx
from database.models import NotificationLog, SchoolClass, Teacher, User
from imports import importer, validator


def lessons_10a():
    return [
        {"lesson_number": 1, "start_time": "08:30", "end_time": "09:15", "subject": "Mathematics",
         "teacher": "John Smith", "room": "204", "homework": "Exercise 5"},
        {"lesson_number": 2, "start_time": "09:25", "end_time": "10:10", "subject": "Chemistry",
         "teacher": "Anna Lee", "room": "301"},
    ]


def lessons_10b():
    return [
        {"lesson_number": 1, "start_time": "08:30", "end_time": "09:15", "subject": "History",
         "teacher": "Mark Twain", "room": "110"},
        {"lesson_number": 2, "start_time": "09:25", "end_time": "10:10", "subject": "Chemistry",
         "teacher": "Anna Lee", "room": "301"},
    ]


def school_days(day) -> list[dict]:
    return [
        {"date": day.isoformat(), "class": "10A", "lessons": lessons_10a()},
        {"date": day.isoformat(), "class": "10B", "lessons": lessons_10b()},
    ]


async def import_obj(obj, notify: bool = True):
    raw = json.dumps(obj).encode()
    async with tx() as s:
        report = await validator.validate(s, raw)
        assert report.valid, report.errors
        return report, await importer.apply(s, report, notify=notify)


async def make_user(telegram_id: int, role: str, name: str, lang: str = "ru", reminders: bool = True) -> int:
    async with tx() as s:
        user = User(telegram_id=telegram_id, language=lang, role=role, reminders_enabled=reminders, first_name=f"U{telegram_id}")
        if role == "student":
            user.class_id = (await s.scalar(select(SchoolClass).where(SchoolClass.name == name))).id
        else:
            user.teacher_id = (await s.scalar(select(Teacher).where(Teacher.full_name == name))).id
        s.add(user)
        await s.flush()
        return user.id


async def logs() -> list[NotificationLog]:
    async with tx() as s:
        return list((await s.scalars(select(NotificationLog).order_by(NotificationLog.id))).unique().all())


async def recipients(kind: str | None = None) -> set[int]:
    return {n.user.telegram_id for n in await logs() if kind is None or n.kind == kind}
