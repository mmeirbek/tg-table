from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.base import Base

LANGUAGES = ("kk", "ru", "en")
ROLES = ("student", "teacher")
REPLACEMENT_STATUSES = ("replaced", "cancelled")
NOTIFICATION_STATUSES = ("pending", "sent", "failed", "blocked", "skipped")


def _now_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SchoolClass(Base):
    __tablename__ = "classes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)


class Teacher(Base):
    __tablename__ = "teachers"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(128), unique=True)


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)


class Room(Base):
    __tablename__ = "rooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)


class Bell(Base):
    """Default start/end time of each lesson number; used when a lesson gives no times."""

    __tablename__ = "bells"
    __table_args__ = (CheckConstraint("start_time < end_time", name="ck_bells_time_order"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    lesson_number: Mapped[int] = mapped_column(SmallInteger, unique=True)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("language IS NULL OR language IN ('kk','ru','en')", name="ck_users_language"),
        CheckConstraint("role IS NULL OR role IN ('student','teacher')", name="ck_users_role"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    first_name: Mapped[str | None] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(64))
    language: Mapped[str | None] = mapped_column(String(2))
    role: Mapped[str | None] = mapped_column(String(16))
    class_id: Mapped[int | None] = mapped_column(ForeignKey("classes.id", ondelete="SET NULL"), index=True)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id", ondelete="SET NULL"), index=True)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # False once Telegram tells us the user blocked the bot; /start sets it back.
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    school_class: Mapped[SchoolClass | None] = relationship(lazy="joined")
    teacher: Mapped[Teacher | None] = relationship(lazy="joined")

    @property
    def is_registered(self) -> bool:
        if self.language is None:
            return False
        if self.role == "student":
            return self.class_id is not None
        if self.role == "teacher":
            return self.teacher_id is not None
        return False


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (
        UniqueConstraint("class_id", "date", "lesson_number", name="uq_lessons_slot"),
        CheckConstraint("start_time < end_time", name="ck_lessons_time_order"),
        Index("ix_lessons_teacher_date", "teacher_id", "date"),
        Index("ix_lessons_date", "date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    lesson_number: Mapped[int] = mapped_column(SmallInteger)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id", ondelete="RESTRICT"))
    room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id", ondelete="RESTRICT"))
    homework: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    school_class: Mapped[SchoolClass] = relationship(lazy="joined")
    subject: Mapped[Subject] = relationship(lazy="joined")
    teacher: Mapped[Teacher | None] = relationship(lazy="joined")
    room: Mapped[Room | None] = relationship(lazy="joined")


class Replacement(Base):
    """A change to one lesson slot. Revoking keeps the row (revoked_at) as history."""

    __tablename__ = "replacements"
    __table_args__ = (
        CheckConstraint("status IN ('replaced','cancelled')", name="ck_replacements_status"),
        Index(
            "uq_replacements_active_slot",
            "class_id",
            "date",
            "lesson_number",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_replacements_date", "date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    lesson_number: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(16))
    old_subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    old_teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id", ondelete="RESTRICT"))
    old_room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id", ondelete="RESTRICT"))
    new_subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    new_teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id", ondelete="RESTRICT"))
    new_room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id", ondelete="RESTRICT"))
    reason: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), server_default="admin", default="admin")
    created_at: Mapped[datetime] = _now_col()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    school_class: Mapped[SchoolClass] = relationship(lazy="joined")
    old_subject: Mapped[Subject | None] = relationship(foreign_keys=[old_subject_id], lazy="joined")
    old_teacher: Mapped[Teacher | None] = relationship(foreign_keys=[old_teacher_id], lazy="joined")
    old_room: Mapped[Room | None] = relationship(foreign_keys=[old_room_id], lazy="joined")
    new_subject: Mapped[Subject | None] = relationship(foreign_keys=[new_subject_id], lazy="joined")
    new_teacher: Mapped[Teacher | None] = relationship(foreign_keys=[new_teacher_id], lazy="joined")
    new_room: Mapped[Room | None] = relationship(foreign_keys=[new_room_id], lazy="joined")


class NotificationLog(Base):
    """Outbox and history of every message the bot sends on its own.

    The unique (user_id, dedupe_key) pair is what stops duplicate notifications.
    """

    __tablename__ = "notification_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notification_logs_user_key"),
        CheckConstraint(
            "status IN ('pending','sent','failed','blocked','skipped')", name="ck_notification_logs_status"
        ),
        Index("ix_notification_logs_pending", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    dedupe_key: Mapped[str] = mapped_column(String(128))
    replacement_id: Mapped[int | None] = mapped_column(
        ForeignKey("replacements.id", ondelete="SET NULL"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), server_default="pending", default="pending")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime] = _now_col()
    created_at: Mapped[datetime] = _now_col()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(lazy="joined")
