"""Request bodies of the admin API."""

from datetime import date, time

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(max_length=128)
    password: str = Field(max_length=256)


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class BellIn(BaseModel):
    lesson_number: int = Field(ge=1, le=20)
    start_time: time
    end_time: time


class BellsIn(BaseModel):
    bells: list[BellIn]


class LessonIn(BaseModel):
    class_id: int
    date: date
    lesson_number: int = Field(ge=1, le=20)
    start_time: time | None = None
    end_time: time | None = None
    subject_id: int
    teacher_id: int | None = None
    room_id: int | None = None
    homework: str | None = Field(default=None, max_length=2000)


class CopyWeekIn(BaseModel):
    class_id: int | None = None
    source_monday: date
    target_monday: date
    overwrite: bool = False


class ReplacementIn(BaseModel):
    class_id: int
    date: date
    lesson_number: int = Field(ge=1, le=20)
    status: str = Field(pattern="^(replaced|cancelled)$")
    new_subject_id: int | None = None
    new_teacher_id: int | None = None
    new_room_id: int | None = None
    reason: str | None = Field(default=None, max_length=500)
