"""Export in the import format, so an export can be imported back unchanged."""

from collections import defaultdict
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from core import timeutil
from services import directory, replacements, schedule


def _hm(t) -> str:
    return t.strftime("%H:%M")


async def export_bundle(session: AsyncSession, start: date, end: date, class_id: int | None = None) -> dict:
    days: dict[tuple[str, date], dict] = defaultdict(dict)
    for lesson in await schedule.list_lessons(session, class_id, start, end):
        day = days[(lesson.school_class.name, lesson.date)]
        day.setdefault("lessons", []).append(
            {
                "lesson_number": lesson.lesson_number,
                "start_time": _hm(lesson.start_time),
                "end_time": _hm(lesson.end_time),
                "subject": lesson.subject.name,
                "teacher": lesson.teacher.full_name if lesson.teacher else None,
                "room": lesson.room.name if lesson.room else None,
                "homework": lesson.homework,
            }
        )
    active = await replacements.list_replacements(session, start, end, class_id, include_revoked=False)
    for r in sorted(active, key=lambda r: r.lesson_number):
        item = {"lesson_number": r.lesson_number, "status": r.status}
        if r.old_subject:
            item["old_subject"] = r.old_subject.name
        if r.status == "replaced":
            if r.new_subject:
                item["new_subject"] = r.new_subject.name
            if r.new_teacher:
                item["new_teacher"] = r.new_teacher.full_name
            if r.new_room:
                item["new_room"] = r.new_room.name
        if r.reason:
            item["reason"] = r.reason
        days[(r.school_class.name, r.date)].setdefault("replacements", []).append(item)

    schedules = [
        {"date": d.isoformat(), "class": cls, **content}
        for (cls, d), content in sorted(days.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
    return {
        "version": 1,
        "exported_at": timeutil.now().isoformat(timespec="seconds"),
        "bells": [
            {"lesson_number": b.lesson_number, "start_time": _hm(b.start_time), "end_time": _hm(b.end_time)}
            for b in await directory.list_bells(session)
        ],
        **{
            kind_name: [directory.display_name(o) for o in await directory.list_items(session, kind_name)]
            for kind_name in directory.KINDS
        },
        "schedules": schedules,
    }
