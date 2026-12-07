"""Writes a validated import in one transaction.

Rules, so a re-import of the same file is harmless:
- a day that has "lessons" replaces that class's lessons on that date (missing numbers are removed);
- a day without "lessons" leaves the lessons alone and only adds replacements;
- an identical active replacement is kept as is and nobody is notified twice.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import ServiceError
from database.models import Lesson
from imports.validator import Report, parse_time
from services import directory, replacements, schedule


async def apply(session: AsyncSession, report: Report, notify: bool = True) -> dict:
    if not report.valid or report.bundle is None:
        raise ServiceError("The file has errors; fix them before importing")
    bundle = report.bundle
    counts = {
        "lessons_saved": 0,
        "lessons_removed": 0,
        "replacements_created": 0,
        "replacements_unchanged": 0,
        "bells": 0,
    }

    for kind_name in directory.KINDS:
        for name in bundle.get(kind_name, []):
            await directory.get_or_create(session, kind_name, name)
    for b in bundle.get("bells", []):
        await directory.upsert_bell(session, b["lesson_number"], parse_time(b["start_time"]), parse_time(b["end_time"]))
        counts["bells"] += 1

    async def ref(kind_name: str, name: str | None) -> int | None:
        return None if not name else (await directory.get_or_create(session, kind_name, name)).id

    for day in bundle.get("schedules", []):
        cls = await directory.get_or_create(session, "classes", day["class"])
        day_date = date.fromisoformat(day["date"])
        if "lessons" in day:
            existing = {
                l.lesson_number: l
                for l in (
                    await session.scalars(select(Lesson).where(Lesson.class_id == cls.id, Lesson.date == day_date))
                ).unique()
            }
            for item in day["lessons"]:
                n = item["lesson_number"]
                start, end = await schedule.resolve_times(
                    session, n, parse_time(item.get("start_time")), parse_time(item.get("end_time"))
                )
                # Resolve names before touching the lesson: lookups autoflush the session.
                values = {
                    "start_time": start,
                    "end_time": end,
                    "subject_id": await ref("subjects", item["subject"]),
                    "teacher_id": await ref("teachers", item.get("teacher")),
                    "room_id": await ref("rooms", item.get("room")),
                    "homework": item.get("homework"),
                }
                lesson = existing.pop(n, None)
                if lesson is None:
                    session.add(Lesson(class_id=cls.id, date=day_date, lesson_number=n, **values))
                else:
                    for key, value in values.items():
                        setattr(lesson, key, value)
                counts["lessons_saved"] += 1
            for stale in existing.values():
                await session.delete(stale)
                counts["lessons_removed"] += 1
            await session.flush()

        for r in day.get("replacements", []):
            _, created = await replacements.create_replacement(
                session,
                class_id=cls.id,
                day=day_date,
                lesson_number=r["lesson_number"],
                status=r["status"],
                new_subject_id=await ref("subjects", r.get("new_subject")),
                new_teacher_id=await ref("teachers", r.get("new_teacher")),
                new_room_id=await ref("rooms", r.get("new_room")),
                reason=r.get("reason"),
                source="import",
                notify=notify,
            )
            counts["replacements_created" if created else "replacements_unchanged"] += 1
    return counts
