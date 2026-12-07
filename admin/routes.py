import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, select, update

from admin import auth
from core import timeutil
from core.errors import ServiceError
from database.base import tx
from database.models import NOTIFICATION_STATUSES, Lesson, NotificationLog, Replacement
from imports import importer, validator
from schemas.api import BellsIn, CopyWeekIn, LessonIn, LoginIn, NameIn, ReplacementIn
from services import directory, export, notifications, replacements, schedule, users

public = APIRouter(prefix="/api")
api = APIRouter(prefix="/api", dependencies=[Depends(auth.require_admin)])

MAX_RANGE_DAYS = 400


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    start = date_from or timeutil.today()
    end = date_to or start + timedelta(days=6)
    if end < start:
        raise ServiceError("'to' date is before 'from' date")
    if (end - start).days > MAX_RANGE_DAYS:
        raise ServiceError(f"The date range may be at most {MAX_RANGE_DAYS} days")
    return start, end


# --- auth ----------------------------------------------------------------


@public.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict:
    client = request.client.host if request.client else "unknown"
    if auth.throttled(client):
        raise HTTPException(status_code=429, detail="Too many failed attempts; try again in 15 minutes")
    if not auth.check_credentials(body.username, body.password):
        auth.record_failure(client)
        raise HTTPException(status_code=401, detail="Wrong username or password")
    auth.clear_failures(client)
    s = auth.get_settings()
    response.set_cookie(
        auth.COOKIE,
        auth.make_token(),
        max_age=s.session_max_age,
        httponly=True,
        samesite="strict",
        secure=s.cookie_secure,
    )
    return {"ok": True}


@public.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@public.get("/me")
async def me(request: Request) -> dict:
    return {"signed_in": auth.is_valid_token(request.cookies.get(auth.COOKIE))}


# --- overview --------------------------------------------------------------


@api.get("/overview")
async def overview() -> dict:
    async with tx() as s:
        counts = {k: len(await directory.list_items(s, k)) for k in directory.KINDS}
        today = timeutil.today()
        counts["lessons_upcoming"] = await s.scalar(select(func.count()).select_from(Lesson).where(Lesson.date >= today))
        counts["replacements_active"] = await s.scalar(
            select(func.count()).select_from(Replacement).where(Replacement.date >= today, Replacement.revoked_at.is_(None))
        )
        notif = dict((await s.execute(select(NotificationLog.status, func.count()).group_by(NotificationLog.status))).all())
        return {
            "today": today.isoformat(),
            "timezone": auth.get_settings().timezone,
            "counts": counts,
            "users": await users.stats(s),
            "notifications": {st: notif.get(st, 0) for st in NOTIFICATION_STATUSES},
            "bot_running": notifications.get_sender() is not None,
        }


# --- directories -----------------------------------------------------------


def _item(obj) -> dict:
    return {"id": obj.id, "name": directory.display_name(obj)}


@api.get("/dir/{kind_name}")
async def list_dir(kind_name: str) -> list[dict]:
    async with tx() as s:
        return [_item(o) for o in await directory.list_items(s, kind_name)]


@api.post("/dir/{kind_name}", status_code=201)
async def create_dir(kind_name: str, body: NameIn) -> dict:
    async with tx() as s:
        return _item(await directory.create(s, kind_name, body.name))


@api.put("/dir/{kind_name}/{item_id}")
async def rename_dir(kind_name: str, item_id: int, body: NameIn) -> dict:
    async with tx() as s:
        return _item(await directory.rename(s, kind_name, item_id, body.name))


@api.delete("/dir/{kind_name}/{item_id}")
async def delete_dir(kind_name: str, item_id: int) -> dict:
    async with tx() as s:
        await directory.remove(s, kind_name, item_id)
    return {"ok": True}


def _bell(b) -> dict:
    return {"lesson_number": b.lesson_number, "start_time": f"{b.start_time:%H:%M}", "end_time": f"{b.end_time:%H:%M}"}


@api.get("/bells")
async def get_bells() -> list[dict]:
    async with tx() as s:
        return [_bell(b) for b in await directory.list_bells(s)]


@api.put("/bells")
async def put_bells(body: BellsIn) -> list[dict]:
    async with tx() as s:
        saved = await directory.replace_bells(s, [(b.lesson_number, b.start_time, b.end_time) for b in body.bells])
        return [_bell(b) for b in saved]


# --- lessons ----------------------------------------------------------------


def _lesson(lesson: Lesson) -> dict:
    return {
        "id": lesson.id,
        "class_id": lesson.class_id,
        "class_name": lesson.school_class.name,
        "date": lesson.date.isoformat(),
        "lesson_number": lesson.lesson_number,
        "start_time": f"{lesson.start_time:%H:%M}",
        "end_time": f"{lesson.end_time:%H:%M}",
        "subject_id": lesson.subject_id,
        "subject": lesson.subject.name,
        "teacher_id": lesson.teacher_id,
        "teacher": lesson.teacher.full_name if lesson.teacher else None,
        "room_id": lesson.room_id,
        "room": lesson.room.name if lesson.room else None,
        "homework": lesson.homework,
    }


@api.get("/lessons")
async def get_lessons(
    class_id: int | None = None, date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to")
) -> list[dict]:
    start, end = _range(date_from, date_to)
    async with tx() as s:
        return [_lesson(lesson) for lesson in await schedule.list_lessons(s, class_id, start, end)]


async def _save_lesson(lesson_id: int | None, body: LessonIn) -> dict:
    async with tx() as s:
        lesson = await schedule.save_lesson(
            s,
            lesson_id=lesson_id,
            class_id=body.class_id,
            day=body.date,
            lesson_number=body.lesson_number,
            start_time=body.start_time,
            end_time=body.end_time,
            subject_id=body.subject_id,
            teacher_id=body.teacher_id,
            room_id=body.room_id,
            homework=body.homework,
        )
        return _lesson(lesson)


@api.post("/lessons", status_code=201)
async def create_lesson(body: LessonIn) -> dict:
    return await _save_lesson(None, body)


@api.put("/lessons/{lesson_id}")
async def update_lesson(lesson_id: int, body: LessonIn) -> dict:
    return await _save_lesson(lesson_id, body)


@api.delete("/lessons/{lesson_id}")
async def remove_lesson(lesson_id: int) -> dict:
    async with tx() as s:
        await schedule.delete_lesson(s, lesson_id)
    return {"ok": True}


@api.post("/lessons/copy-week")
async def copy_week(body: CopyWeekIn) -> dict:
    async with tx() as s:
        n = await schedule.copy_week(s, body.class_id, body.source_monday, body.target_monday, body.overwrite)
    return {"copied": n}


# --- replacements ------------------------------------------------------------


def _name(obj) -> str | None:
    return None if obj is None else directory.display_name(obj)


async def _replacement(s, r: Replacement) -> dict:
    rows = await s.execute(
        select(NotificationLog.status, func.count())
        .where(NotificationLog.replacement_id == r.id)
        .group_by(NotificationLog.status)
    )
    return {
        "id": r.id,
        "class_id": r.class_id,
        "class_name": r.school_class.name,
        "date": r.date.isoformat(),
        "lesson_number": r.lesson_number,
        "status": r.status,
        "old_subject": _name(r.old_subject),
        "old_teacher": _name(r.old_teacher),
        "old_room": _name(r.old_room),
        "new_subject": _name(r.new_subject),
        "new_teacher": _name(r.new_teacher),
        "new_room": _name(r.new_room),
        "reason": r.reason,
        "source": r.source,
        "created_at": r.created_at.isoformat(timespec="seconds"),
        "revoked_at": r.revoked_at.isoformat(timespec="seconds") if r.revoked_at else None,
        "notifications": dict(rows.all()),
    }


@api.get("/replacements")
async def get_replacements(
    class_id: int | None = None,
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    include_revoked: bool = True,
) -> list[dict]:
    start, end = _range(date_from, date_to)
    async with tx() as s:
        items = await replacements.list_replacements(s, start, end, class_id, include_revoked)
        return [await _replacement(s, r) for r in items]


@api.post("/replacements", status_code=201)
async def create_replacement(body: ReplacementIn) -> dict:
    async with tx() as s:
        repl, created = await replacements.create_replacement(
            s,
            class_id=body.class_id,
            day=body.date,
            lesson_number=body.lesson_number,
            status=body.status,
            new_subject_id=body.new_subject_id,
            new_teacher_id=body.new_teacher_id,
            new_room_id=body.new_room_id,
            reason=body.reason,
        )
        out = await _replacement(s, repl)
    notifications.kick()
    return {**out, "created": created}


@api.post("/replacements/{replacement_id}/revoke")
async def revoke_replacement(replacement_id: int) -> dict:
    async with tx() as s:
        repl = await replacements.revoke_replacement(s, replacement_id)
        out = await _replacement(s, repl)
    notifications.kick()
    return out


# --- import / export --------------------------------------------------------


async def _read_upload(file: UploadFile) -> bytes:
    raw = await file.read(validator.MAX_FILE_BYTES + 1)
    return raw


@api.post("/import/validate")
async def import_validate(file: UploadFile = File(...)) -> dict:
    raw = await _read_upload(file)
    async with tx() as s:
        return (await validator.validate(s, raw)).as_dict()


@api.post("/import")
async def import_run(file: UploadFile = File(...), notify: bool = Form(True)) -> dict:
    raw = await _read_upload(file)
    async with tx() as s:
        report = await validator.validate(s, raw)
        if not report.valid:
            return {**report.as_dict(), "imported": False}
        counts = await importer.apply(s, report, notify=notify)
    notifications.kick()
    return {**report.as_dict(), "imported": True, "result": counts}


@api.get("/export")
async def export_json(
    class_id: int | None = None,
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
) -> Response:
    start, end = _range(date_from, date_to)
    async with tx() as s:
        data = await export.export_bundle(s, start, end, class_id)
    body = json.dumps(data, ensure_ascii=False, indent=2)
    filename = f"tg-table-{start}-{end}.json"
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/schema")
async def import_schema() -> dict:
    return validator.SCHEMA


# --- notifications ----------------------------------------------------------


@api.get("/notifications")
async def get_notifications(status: str | None = None, limit: int = Query(200, ge=1, le=1000)) -> list[dict]:
    q = select(NotificationLog).order_by(NotificationLog.id.desc()).limit(limit)
    if status:
        q = q.where(NotificationLog.status == status)
    async with tx() as s:
        rows = (await s.scalars(q)).unique().all()
        return [
            {
                "id": n.id,
                "kind": n.kind,
                "status": n.status,
                "attempts": n.attempts,
                "error": n.error,
                "text": n.text,
                "replacement_id": n.replacement_id,
                "user": n.user.first_name or n.user.username or str(n.user.telegram_id),
                "user_role": n.user.role,
                "created_at": n.created_at.isoformat(timespec="seconds"),
                "sent_at": n.sent_at.isoformat(timespec="seconds") if n.sent_at else None,
            }
            for n in rows
        ]


@api.post("/notifications/retry-failed")
async def retry_failed() -> dict:
    async with tx() as s:
        result = await s.execute(
            update(NotificationLog)
            .where(NotificationLog.status == "failed")
            .values(status="pending", attempts=0, next_attempt_at=timeutil.now())
        )
    notifications.kick()
    return {"requeued": result.rowcount}
