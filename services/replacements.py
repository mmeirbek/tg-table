"""Creating and revoking replacements; both queue notifications for the affected people."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import timeutil
from core.errors import NotFound, ServiceError
from database.models import REPLACEMENT_STATUSES, Lesson, Replacement
from services import notifications


async def create_replacement(
    session: AsyncSession,
    *,
    class_id: int,
    day: date,
    lesson_number: int,
    status: str,
    new_subject_id: int | None = None,
    new_teacher_id: int | None = None,
    new_room_id: int | None = None,
    reason: str | None = None,
    source: str = "admin",
    notify: bool = True,
) -> tuple[Replacement, bool]:
    """Returns (replacement, created). An identical active replacement is returned unchanged."""
    if status not in REPLACEMENT_STATUSES:
        raise ServiceError(f"Status must be one of: {', '.join(REPLACEMENT_STATUSES)}")
    lesson = await session.scalar(
        select(Lesson).where(Lesson.class_id == class_id, Lesson.date == day, Lesson.lesson_number == lesson_number)
    )
    if lesson is None:
        raise NotFound(f"There is no lesson {lesson_number} on {day} for this class")
    reason = (reason or "").strip() or None
    if status == "cancelled":
        new_subject_id = new_teacher_id = new_room_id = None
    else:
        new_subject_id = new_subject_id or lesson.subject_id
        new_teacher_id = new_teacher_id or lesson.teacher_id
        new_room_id = new_room_id or lesson.room_id
        if (new_subject_id, new_teacher_id, new_room_id) == (lesson.subject_id, lesson.teacher_id, lesson.room_id):
            raise ServiceError("A replacement must change the subject, the teacher or the room")

    active = await session.scalar(
        select(Replacement).where(
            Replacement.class_id == class_id,
            Replacement.date == day,
            Replacement.lesson_number == lesson_number,
            Replacement.revoked_at.is_(None),
        )
    )
    if active is not None:
        same = (active.status, active.new_subject_id, active.new_teacher_id, active.new_room_id, active.reason) == (
            status,
            new_subject_id,
            new_teacher_id,
            new_room_id,
            reason,
        )
        if same:
            return active, False
        active.revoked_at = timeutil.now()
        await session.flush()

    repl = Replacement(
        class_id=class_id,
        date=day,
        lesson_number=lesson_number,
        status=status,
        old_subject_id=lesson.subject_id,
        old_teacher_id=lesson.teacher_id,
        old_room_id=lesson.room_id,
        new_subject_id=new_subject_id,
        new_teacher_id=new_teacher_id,
        new_room_id=new_room_id,
        reason=reason,
        source=source,
    )
    session.add(repl)
    await session.flush()
    await session.refresh(repl)
    if notify:
        await notifications.enqueue_replacement(session, repl, "created")
    return repl, True


async def revoke_replacement(session: AsyncSession, replacement_id: int, notify: bool = True) -> Replacement:
    repl = await session.get(Replacement, replacement_id)
    if repl is None:
        raise NotFound(f"Replacement #{replacement_id} not found")
    if repl.revoked_at is not None:
        raise ServiceError("This replacement is already withdrawn")
    repl.revoked_at = timeutil.now()
    await session.flush()
    if notify:
        await notifications.enqueue_replacement(session, repl, "revoked")
    return repl


async def list_replacements(
    session: AsyncSession, start: date, end: date, class_id: int | None = None, include_revoked: bool = True
) -> list[Replacement]:
    q = select(Replacement).where(Replacement.date.between(start, end))
    if class_id is not None:
        q = q.where(Replacement.class_id == class_id)
    if not include_revoked:
        q = q.where(Replacement.revoked_at.is_(None))
    q = q.order_by(Replacement.date.desc(), Replacement.lesson_number, Replacement.created_at.desc())
    return list((await session.scalars(q)).unique().all())
