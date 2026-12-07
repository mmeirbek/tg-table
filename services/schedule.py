"""The effective timetable: lessons with active replacements applied."""

from dataclasses import dataclass
from datetime import date, time, timedelta

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import Conflict, NotFound, ServiceError
from database.models import Lesson, Replacement
from services import directory


@dataclass
class Entry:
    date: date
    lesson_number: int
    start_time: time | None
    end_time: time | None
    class_name: str
    subject: str
    teacher: str | None
    room: str | None
    homework: str | None
    # normal | replaced | cancelled | removed (teacher view: the lesson went to someone else)
    status: str = "normal"
    old_subject: str | None = None
    old_teacher: str | None = None
    old_room: str | None = None
    reason: str | None = None


def _name(obj) -> str | None:
    return None if obj is None else directory.display_name(obj)


def _entry(lesson: Lesson | None, repl: Replacement | None, bells: dict[int, tuple[time, time]]) -> Entry:
    if lesson is not None:
        e = Entry(
            date=lesson.date,
            lesson_number=lesson.lesson_number,
            start_time=lesson.start_time,
            end_time=lesson.end_time,
            class_name=lesson.school_class.name,
            subject=lesson.subject.name,
            teacher=_name(lesson.teacher),
            room=_name(lesson.room),
            homework=lesson.homework,
        )
    else:
        # The lesson was removed after the replacement was made; show what the replacement knows.
        assert repl is not None
        start, end = bells.get(repl.lesson_number, (None, None))
        e = Entry(
            date=repl.date,
            lesson_number=repl.lesson_number,
            start_time=start,
            end_time=end,
            class_name=repl.school_class.name,
            subject=_name(repl.old_subject) or "?",
            teacher=_name(repl.old_teacher),
            room=_name(repl.old_room),
            homework=None,
        )
    if repl is None:
        return e
    e.reason = repl.reason
    e.old_subject, e.old_teacher, e.old_room = e.subject, e.teacher, e.room
    if repl.status == "cancelled":
        e.status = "cancelled"
        return e
    e.status = "replaced"
    e.subject = _name(repl.new_subject) or e.subject
    e.teacher = _name(repl.new_teacher) or e.teacher
    e.room = _name(repl.new_room) or e.room
    return e


def _sort(entries: list[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda e: (e.date, e.start_time or time(0), e.lesson_number, e.class_name))


async def class_schedule(session: AsyncSession, class_id: int, start: date, end: date) -> list[Entry]:
    lessons = (
        await session.scalars(
            select(Lesson).where(Lesson.class_id == class_id, Lesson.date.between(start, end))
        )
    ).unique().all()
    repls = (
        await session.scalars(
            select(Replacement).where(
                Replacement.class_id == class_id,
                Replacement.date.between(start, end),
                Replacement.revoked_at.is_(None),
            )
        )
    ).unique().all()
    bells = await directory.bell_map(session)
    by_slot = {(r.date, r.lesson_number): r for r in repls}
    entries = [_entry(lesson, by_slot.pop((lesson.date, lesson.lesson_number), None), bells) for lesson in lessons]
    entries += [_entry(None, r, bells) for r in by_slot.values()]
    return _sort(entries)


async def teacher_schedule(session: AsyncSession, teacher_id: int, start: date, end: date) -> list[Entry]:
    """The teacher's own lessons plus lessons they took over, with changes applied."""
    repls = (
        await session.scalars(
            select(Replacement).where(
                Replacement.date.between(start, end),
                Replacement.revoked_at.is_(None),
                or_(Replacement.new_teacher_id == teacher_id, Replacement.old_teacher_id == teacher_id),
            )
        )
    ).unique().all()
    slot_filters = [
        and_(Lesson.class_id == r.class_id, Lesson.date == r.date, Lesson.lesson_number == r.lesson_number)
        for r in repls
    ]
    lessons = (
        await session.scalars(
            select(Lesson).where(
                Lesson.date.between(start, end),
                or_(Lesson.teacher_id == teacher_id, *slot_filters),
            )
        )
    ).unique().all()
    all_repls = {(r.class_id, r.date, r.lesson_number): r for r in repls}
    # A replacement on one of this teacher's lessons may not mention them (e.g. a room change).
    own_slots = [(l.class_id, l.date, l.lesson_number) for l in lessons if l.teacher_id == teacher_id]
    if own_slots:
        extra = (
            await session.scalars(
                select(Replacement).where(
                    Replacement.revoked_at.is_(None),
                    or_(
                        *[
                            and_(Replacement.class_id == c, Replacement.date == d, Replacement.lesson_number == n)
                            for c, d, n in own_slots
                        ]
                    ),
                )
            )
        ).unique().all()
        for r in extra:
            all_repls.setdefault((r.class_id, r.date, r.lesson_number), r)
    bells = await directory.bell_map(session)
    entries = []
    seen = set()
    for lesson in lessons:
        key = (lesson.class_id, lesson.date, lesson.lesson_number)
        seen.add(key)
        repl = all_repls.get(key)
        e = _entry(lesson, repl, bells)
        effective_teacher = (repl.new_teacher_id or lesson.teacher_id) if repl and repl.status == "replaced" else lesson.teacher_id
        if lesson.teacher_id == teacher_id and effective_teacher != teacher_id:
            e.status = "removed"
        elif lesson.teacher_id != teacher_id and effective_teacher != teacher_id:
            continue
        entries.append(e)
    for key, repl in all_repls.items():
        if key not in seen and repl.new_teacher_id == teacher_id and repl.status == "replaced":
            entries.append(_entry(None, repl, bells))
    return _sort(entries)


async def schedule_for_user(session: AsyncSession, user, start: date, end: date) -> list[Entry]:
    if user.role == "student" and user.class_id:
        return await class_schedule(session, user.class_id, start, end)
    if user.role == "teacher" and user.teacher_id:
        return await teacher_schedule(session, user.teacher_id, start, end)
    return []


# --- lesson editing (admin) ----------------------------------------------


async def list_lessons(session: AsyncSession, class_id: int | None, start: date, end: date) -> list[Lesson]:
    q = select(Lesson).where(Lesson.date.between(start, end))
    if class_id is not None:
        q = q.where(Lesson.class_id == class_id)
    q = q.order_by(Lesson.date, Lesson.lesson_number)
    return list((await session.scalars(q)).unique().all())


async def resolve_times(
    session: AsyncSession, number: int, start: time | None, end: time | None
) -> tuple[time, time]:
    if start is None or end is None:
        bell = (await directory.bell_map(session)).get(number)
        if bell is None:
            raise ServiceError(
                f"Lesson {number}: give start and end time, or add lesson {number} to the bell schedule"
            )
        start, end = start or bell[0], end or bell[1]
    if start >= end:
        raise ServiceError(f"Lesson {number}: start time must be before end time")
    return start, end


async def save_lesson(
    session: AsyncSession,
    *,
    lesson_id: int | None,
    class_id: int,
    day: date,
    lesson_number: int,
    start_time: time | None,
    end_time: time | None,
    subject_id: int,
    teacher_id: int | None,
    room_id: int | None,
    homework: str | None,
) -> Lesson:
    if not 1 <= lesson_number <= 20:
        raise ServiceError("Lesson number must be between 1 and 20")
    await directory.get(session, "classes", class_id)
    await directory.get(session, "subjects", subject_id)
    if teacher_id is not None:
        await directory.get(session, "teachers", teacher_id)
    if room_id is not None:
        await directory.get(session, "rooms", room_id)
    start, end = await resolve_times(session, lesson_number, start_time, end_time)
    clash = await session.scalar(
        select(Lesson).where(
            Lesson.class_id == class_id, Lesson.date == day, Lesson.lesson_number == lesson_number
        )
    )
    if lesson_id is None:
        if clash is not None:
            raise Conflict(f"Lesson {lesson_number} on {day} already exists for this class")
        lesson = Lesson(class_id=class_id, date=day, lesson_number=lesson_number)
        session.add(lesson)
    else:
        lesson = await session.get(Lesson, lesson_id)
        if lesson is None:
            raise NotFound(f"Lesson #{lesson_id} not found")
        if clash is not None and clash.id != lesson_id:
            raise Conflict(f"Lesson {lesson_number} on {day} already exists for this class")
        lesson.class_id, lesson.date, lesson.lesson_number = class_id, day, lesson_number
    lesson.start_time, lesson.end_time = start, end
    lesson.subject_id, lesson.teacher_id, lesson.room_id = subject_id, teacher_id, room_id
    lesson.homework = (homework or "").strip() or None
    await session.flush()
    await session.refresh(lesson)
    return lesson


async def delete_lesson(session: AsyncSession, lesson_id: int) -> None:
    lesson = await session.get(Lesson, lesson_id)
    if lesson is None:
        raise NotFound(f"Lesson #{lesson_id} not found")
    await session.delete(lesson)
    await session.flush()


async def copy_week(
    session: AsyncSession, class_id: int | None, source_monday: date, target_monday: date, overwrite: bool
) -> int:
    """Copy a week's lessons (without homework) to another week. Returns lessons written."""
    if source_monday.weekday() != 0 or target_monday.weekday() != 0:
        raise ServiceError("Both weeks must be given by their Monday")
    if source_monday == target_monday:
        raise ServiceError("Source and target week are the same")
    shift = target_monday - source_monday
    src = await list_lessons(session, class_id, source_monday, source_monday + timedelta(days=6))
    if not src:
        raise ServiceError("The source week has no lessons")
    target_end = target_monday + timedelta(days=6)
    classes = {l.class_id for l in src}
    existing = await session.scalars(
        select(Lesson.id).where(Lesson.class_id.in_(classes), Lesson.date.between(target_monday, target_end))
    )
    if existing.first() is not None:
        if not overwrite:
            raise Conflict("The target week already has lessons; tick 'overwrite' to replace them")
        await session.execute(
            delete(Lesson).where(Lesson.class_id.in_(classes), Lesson.date.between(target_monday, target_end))
        )
    for l in src:
        session.add(
            Lesson(
                class_id=l.class_id,
                date=l.date + shift,
                lesson_number=l.lesson_number,
                start_time=l.start_time,
                end_time=l.end_time,
                subject_id=l.subject_id,
                teacher_id=l.teacher_id,
                room_id=l.room_id,
            )
        )
    await session.flush()
    return len(src)
