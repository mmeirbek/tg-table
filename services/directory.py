"""Classes, teachers, subjects, rooms and bells."""

from dataclasses import dataclass
from datetime import time

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import Conflict, NotFound, ServiceError
from database.models import Bell, Room, SchoolClass, Subject, Teacher


@dataclass(frozen=True)
class Kind:
    model: type
    field: str
    max_len: int
    label: str


KINDS: dict[str, Kind] = {
    "classes": Kind(SchoolClass, "name", 32, "Class"),
    "teachers": Kind(Teacher, "full_name", 128, "Teacher"),
    "subjects": Kind(Subject, "name", 128, "Subject"),
    "rooms": Kind(Room, "name", 32, "Room"),
}


def kind(name: str) -> Kind:
    if name not in KINDS:
        raise NotFound(f"Unknown directory '{name}'")
    return KINDS[name]


def clean_name(value: object, k: Kind) -> str:
    name = " ".join(str(value).split())
    if not name:
        raise ServiceError(f"{k.label} name must not be empty")
    if len(name) > k.max_len:
        raise ServiceError(f"{k.label} name is longer than {k.max_len} characters")
    return name


async def list_items(session: AsyncSession, kind_name: str) -> list:
    k = kind(kind_name)
    col = getattr(k.model, k.field)
    return list((await session.scalars(select(k.model).order_by(col))).all())


async def find_by_name(session: AsyncSession, kind_name: str, name: str):
    k = kind(kind_name)
    col = getattr(k.model, k.field)
    return await session.scalar(select(k.model).where(func.lower(col) == clean_name(name, k).lower()))


async def get_or_create(session: AsyncSession, kind_name: str, name: str):
    k = kind(kind_name)
    existing = await find_by_name(session, kind_name, name)
    if existing is not None:
        return existing
    obj = k.model(**{k.field: clean_name(name, k)})
    session.add(obj)
    await session.flush()
    return obj


async def create(session: AsyncSession, kind_name: str, name: str):
    k = kind(kind_name)
    if await find_by_name(session, kind_name, name) is not None:
        raise Conflict(f"{k.label} '{clean_name(name, k)}' already exists")
    return await get_or_create(session, kind_name, name)


async def get(session: AsyncSession, kind_name: str, item_id: int):
    k = kind(kind_name)
    obj = await session.get(k.model, item_id)
    if obj is None:
        raise NotFound(f"{k.label} #{item_id} not found")
    return obj


async def rename(session: AsyncSession, kind_name: str, item_id: int, name: str):
    k = kind(kind_name)
    obj = await get(session, kind_name, item_id)
    other = await find_by_name(session, kind_name, name)
    if other is not None and other.id != item_id:
        raise Conflict(f"{k.label} '{clean_name(name, k)}' already exists")
    setattr(obj, k.field, clean_name(name, k))
    await session.flush()
    return obj


async def remove(session: AsyncSession, kind_name: str, item_id: int) -> None:
    k = kind(kind_name)
    obj = await get(session, kind_name, item_id)
    try:
        async with session.begin_nested():
            await session.delete(obj)
            await session.flush()
    except IntegrityError:
        raise Conflict(
            f"{k.label} is used in lessons or replacements; change or delete those first"
        ) from None


def display_name(obj) -> str:
    return obj.full_name if isinstance(obj, Teacher) else obj.name


# --- bells ---------------------------------------------------------------


async def list_bells(session: AsyncSession) -> list[Bell]:
    return list((await session.scalars(select(Bell).order_by(Bell.lesson_number))).all())


async def bell_map(session: AsyncSession) -> dict[int, tuple[time, time]]:
    return {b.lesson_number: (b.start_time, b.end_time) for b in await list_bells(session)}


async def replace_bells(session: AsyncSession, bells: list[tuple[int, time, time]]) -> list[Bell]:
    numbers = [n for n, _, _ in bells]
    if len(numbers) != len(set(numbers)):
        raise ServiceError("Each lesson number may appear only once in the bell schedule")
    for n, start, end in bells:
        if not 1 <= n <= 20:
            raise ServiceError(f"Lesson number {n} must be between 1 and 20")
        if start >= end:
            raise ServiceError(f"Lesson {n}: start time must be before end time")
    await session.execute(delete(Bell))
    for n, start, end in sorted(bells):
        session.add(Bell(lesson_number=n, start_time=start, end_time=end))
    await session.flush()
    return await list_bells(session)


async def upsert_bell(session: AsyncSession, number: int, start: time, end: time) -> None:
    bell = await session.scalar(select(Bell).where(Bell.lesson_number == number))
    if bell is None:
        session.add(Bell(lesson_number=number, start_time=start, end_time=end))
    else:
        bell.start_time, bell.end_time = start, end
    await session.flush()
