from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import ServiceError
from database.models import LANGUAGES, ROLES, SchoolClass, Teacher, User


async def get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    return await session.scalar(select(User).where(User.telegram_id == telegram_id))


async def register(session: AsyncSession, telegram_id: int, first_name: str | None, username: str | None) -> User:
    user = await get_by_telegram_id(session, telegram_id)
    if user is None:
        user = User(telegram_id=telegram_id)
        session.add(user)
    user.first_name = (first_name or "")[:128] or None
    user.username = (username or "")[:64] or None
    user.is_active = True
    await session.flush()
    return user


async def set_language(session: AsyncSession, user: User, lang: str) -> None:
    if lang not in LANGUAGES:
        raise ServiceError("Unknown language")
    user.language = lang
    await session.flush()


async def set_role(session: AsyncSession, user: User, role: str) -> None:
    if role not in ROLES:
        raise ServiceError("Unknown role")
    user.role = role
    user.class_id = None
    user.teacher_id = None
    await session.flush()


async def set_class(session: AsyncSession, user: User, class_id: int) -> SchoolClass:
    cls = await session.get(SchoolClass, class_id)
    if cls is None:
        raise ServiceError("Class not found")
    user.role, user.class_id, user.teacher_id = "student", cls.id, None
    await session.flush()
    return cls


async def set_teacher(session: AsyncSession, user: User, teacher_id: int) -> Teacher:
    teacher = await session.get(Teacher, teacher_id)
    if teacher is None:
        raise ServiceError("Teacher not found")
    user.role, user.teacher_id, user.class_id = "teacher", teacher.id, None
    await session.flush()
    return teacher


async def toggle_reminders(session: AsyncSession, user: User) -> bool:
    user.reminders_enabled = not user.reminders_enabled
    await session.flush()
    return user.reminders_enabled


async def stats(session: AsyncSession) -> dict:
    rows = await session.execute(select(User.role, func.count()).group_by(User.role))
    by_role = {role or "unregistered": n for role, n in rows.all()}
    return {"total": sum(by_role.values()), "by_role": by_role}
