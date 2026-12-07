"""Checks an import file and explains every problem in plain words before anything is written."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core import timeutil
from database.models import Lesson, SchoolClass
from services import directory

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "import_schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
MAX_FILE_BYTES = 5 * 1024 * 1024

_bundle_validator = Draft202012Validator(
    {"$ref": "#/$defs/bundle", "$defs": SCHEMA["$defs"]}, format_checker=FormatChecker()
)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    bundle: dict | None = None
    single_day: bool = False

    @property
    def valid(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"valid": self.valid, "errors": self.errors, "warnings": self.warnings, "summary": self.summary}


def parse_time(value: str | None) -> time | None:
    return None if value is None else time.fromisoformat(value)


def clean_optional(value) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


# --- structure -------------------------------------------------------------


def _path(parts, single_day: bool) -> str:
    out = ""
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else p)
    if single_day and out.startswith("schedules[0]"):
        out = out[len("schedules[0]") :].lstrip(".")
    return out or "file"


def _message(err: ValidationError) -> str:
    v = err.validator
    inst = err.instance
    last = err.path[-1] if err.path else None
    if v == "required":
        missing = err.message.split("'")[1] if "'" in err.message else err.message
        return f"missing required field '{missing}'"
    if v == "additionalProperties":
        extra = sorted(set(inst) - set(err.schema.get("properties", {})))
        return "unknown field(s): " + ", ".join(f"'{e}'" for e in extra)
    if v == "pattern" and last in ("start_time", "end_time"):
        return f"time must look like HH:MM, for example 08:30; got {json.dumps(inst, ensure_ascii=False)}"
    if v in ("pattern", "format") and last == "date":
        return f"date must be a real date written as YYYY-MM-DD; got {json.dumps(inst, ensure_ascii=False)}"
    if v in ("pattern", "minLength"):
        return "must not be empty"
    if v == "type":
        expected = err.validator_value
        expected = " or ".join(expected) if isinstance(expected, list) else expected
        return f"must be {expected}; got {json.dumps(inst, ensure_ascii=False)}"
    if v in ("enum", "const"):
        allowed = err.validator_value if v == "enum" else [err.validator_value]
        return f"must be one of {', '.join(json.dumps(a) for a in allowed)}; got {json.dumps(inst, ensure_ascii=False)}"
    if v == "minimum":
        return f"must be at least {err.validator_value}; got {inst}"
    if v == "maximum":
        return f"must be at most {err.validator_value}; got {inst}"
    if v == "maxLength":
        return f"is longer than {err.validator_value} characters"
    if v == "maxItems":
        return f"has more than {err.validator_value} items"
    if v == "minProperties":
        return "is empty"
    if v == "anyOf" and isinstance(inst, dict) and "status" in inst:
        return "a 'replaced' replacement needs at least one of new_subject, new_teacher, new_room"
    if v == "anyOf" and isinstance(inst, dict) and "date" in inst:
        return "a day needs 'lessons', 'replacements' or both"
    if v == "oneOf" and last in ("teacher", "room", "new_teacher", "new_room"):
        return f"must be a non-empty text or null; got {json.dumps(inst, ensure_ascii=False)}"
    return err.message


def normalize(obj) -> tuple[dict | None, bool, str | None]:
    """Returns (bundle, single_day, error). Every accepted shape becomes a bundle."""
    if isinstance(obj, list):
        return {"schedules": obj}, False, None
    if isinstance(obj, dict):
        if {"date", "class", "lessons", "replacements"} & set(obj):
            return {"schedules": [obj]}, True, None
        return obj, False, None
    return None, False, "the file must contain a JSON object or a list of objects"


def parse(raw: bytes) -> tuple[object, str | None]:
    if len(raw) > MAX_FILE_BYTES:
        return None, f"the file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "the file is not UTF-8 text"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"


def _normalize_names(bundle: dict) -> None:
    for day in bundle.get("schedules", []):
        day["class"] = " ".join(day["class"].split())
        for lesson in day.get("lessons", []):
            for key in ("teacher", "room"):
                lesson[key] = clean_optional(lesson.get(key))
            lesson["subject"] = " ".join(lesson["subject"].split())
            lesson["homework"] = (lesson.get("homework") or "").strip() or None
        for r in day.get("replacements", []):
            for key in ("new_subject", "new_teacher", "new_room", "old_subject"):
                r[key] = clean_optional(r.get(key))
            r["reason"] = (r.get("reason") or "").strip() or None


def validate_structure(raw: bytes) -> Report:
    """Everything that can be checked without the database."""
    report = Report()
    obj, error = parse(raw)
    if error:
        report.errors.append(error)
        return report
    bundle, single, error = normalize(obj)
    if error:
        report.errors.append(error)
        return report
    report.single_day = single
    errors = sorted(_bundle_validator.iter_errors(bundle), key=lambda e: [str(p) for p in e.path])
    for err in errors:
        report.errors.append(f"{_path(err.path, single)}: {_message(err)}")
    if report.errors:
        return report
    _normalize_names(bundle)
    _check_semantics(bundle, report)
    report.bundle = bundle
    return report


def _check_semantics(bundle: dict, report: Report) -> None:
    single = report.single_day
    numbers = Counter(b["lesson_number"] for b in bundle.get("bells", []))
    for n, count in numbers.items():
        if count > 1:
            report.errors.append(f"bells: lesson {n} appears {count} times")
    for i, b in enumerate(bundle.get("bells", [])):
        if parse_time(b["start_time"]) >= parse_time(b["end_time"]):
            report.errors.append(f"bells[{i}]: start_time must be before end_time")

    seen_days: dict[tuple[str, str], int] = {}
    for d, day in enumerate(bundle.get("schedules", [])):
        where = _path(["schedules", d], single)
        key = (day["class"].lower(), day["date"])
        if key in seen_days:
            report.errors.append(
                f"{where}: class {day['class']} on {day['date']} is already given in schedules[{seen_days[key]}]"
            )
        seen_days.setdefault(key, d)

        lessons = day.get("lessons", [])
        by_number = {}
        for i, lesson in enumerate(lessons):
            lw = _path(["schedules", d, "lessons", i], single)
            n = lesson["lesson_number"]
            if n in by_number:
                report.errors.append(f"{lw}: lesson number {n} appears twice on this day")
            by_number[n] = lesson
            has_start, has_end = "start_time" in lesson, "end_time" in lesson
            if has_start != has_end:
                report.errors.append(f"{lw}: give both start_time and end_time, or neither (bell times are used)")
            elif has_start and parse_time(lesson["start_time"]) >= parse_time(lesson["end_time"]):
                report.errors.append(f"{lw}: start_time {lesson['start_time']} must be before end_time {lesson['end_time']}")
        timed = sorted(
            (parse_time(lesson["start_time"]), parse_time(lesson["end_time"]), lesson["lesson_number"])
            for lesson in lessons
            if "start_time" in lesson and "end_time" in lesson
        )
        for (_, e1, n1), (s2, _, n2) in zip(timed, timed[1:], strict=False):
            if s2 < e1:
                report.errors.append(f"{where}: lessons {n1} and {n2} overlap in time")

        repl_numbers = set()
        for i, r in enumerate(day.get("replacements", [])):
            rw = _path(["schedules", d, "replacements", i], single)
            n = r["lesson_number"]
            if n in repl_numbers:
                report.errors.append(f"{rw}: lesson {n} has more than one replacement on this day")
            repl_numbers.add(n)
            if "lessons" not in day:
                continue  # checked against the database
            lesson = by_number.get(n)
            if lesson is None:
                report.errors.append(f"{rw}: there is no lesson {n} in this day's lessons")
                continue
            if r.get("old_subject") and r["old_subject"].lower() != lesson["subject"].lower():
                report.errors.append(
                    f"{rw}: old_subject is '{r['old_subject']}' but lesson {n} is '{lesson['subject']}'"
                )
            if r["status"] == "replaced" and not _changes(r, lesson):
                report.errors.append(f"{rw}: the replacement changes nothing (same subject, teacher and room)")


def _changes(r: dict, lesson: dict) -> bool:
    pairs = (("new_subject", "subject"), ("new_teacher", "teacher"), ("new_room", "room"))
    return any(r.get(new) and (r[new] or "").lower() != (lesson.get(old) or "").lower() for new, old in pairs)


# --- database ------------------------------------------------------------


async def validate(session: AsyncSession, raw: bytes) -> Report:
    report = validate_structure(raw)
    if not report.valid:
        return report
    bundle = report.bundle
    single = report.single_day
    schedules = bundle.get("schedules", [])

    bells = {n: v for n, v in (await directory.bell_map(session)).items()}
    for b in bundle.get("bells", []):
        bells[b["lesson_number"]] = (parse_time(b["start_time"]), parse_time(b["end_time"]))

    today = timeutil.today()
    past_days = 0
    slot_teachers: dict[tuple[str, int, str], list[str]] = defaultdict(list)
    for d, day in enumerate(schedules):
        if date.fromisoformat(day["date"]) < today:
            past_days += 1
        for i, lesson in enumerate(day.get("lessons", [])):
            n = lesson["lesson_number"]
            if "start_time" not in lesson and n not in bells:
                report.errors.append(
                    f"{_path(['schedules', d, 'lessons', i], single)}: no start_time/end_time and no bell "
                    f"for lesson {n}; add the times or a 'bells' list"
                )
            if lesson.get("teacher"):
                slot_teachers[(day["date"], n, lesson["teacher"].lower())].append(day["class"])
        if "lessons" not in day and day.get("replacements"):
            await _check_db_replacements(session, day, d, single, report)

    for (day_s, n, _teacher), classes in slot_teachers.items():
        if len(classes) > 1:
            report.warnings.append(
                f"{day_s}, lesson {n}: the same teacher teaches {', '.join(classes)} at the same time"
            )
    if past_days:
        report.warnings.append(
            f"{past_days} day(s) are in the past: they will be saved, but nobody is notified about them"
        )

    new_items = await _new_directory_items(session, bundle)
    for kind_name, names in new_items.items():
        if names:
            report.warnings.append(f"new {kind_name} will be created: {', '.join(sorted(names))}")

    report.summary = {
        "days": len(schedules),
        "classes": sorted({day["class"] for day in schedules}),
        "lessons": sum(len(day.get("lessons", [])) for day in schedules),
        "replacements": sum(len(day.get("replacements", [])) for day in schedules),
        "bells": len(bundle.get("bells", [])),
        "new": {k: len(v) for k, v in new_items.items()},
    }
    return report


async def _check_db_replacements(session: AsyncSession, day: dict, d: int, single: bool, report: Report) -> None:
    cls = await session.scalar(select(SchoolClass).where(func.lower(SchoolClass.name) == day["class"].lower()))
    day_date = date.fromisoformat(day["date"])
    for i, r in enumerate(day["replacements"]):
        rw = _path(["schedules", d, "replacements", i], single)
        if cls is None:
            report.errors.append(f"{rw}: class {day['class']} does not exist yet, so it has no lessons to replace")
            continue
        lesson = await session.scalar(
            select(Lesson).where(
                Lesson.class_id == cls.id, Lesson.date == day_date, Lesson.lesson_number == r["lesson_number"]
            )
        )
        if lesson is None:
            report.errors.append(
                f"{rw}: class {day['class']} has no lesson {r['lesson_number']} on {day['date']} in the timetable"
            )
            continue
        if r.get("old_subject") and r["old_subject"].lower() != lesson.subject.name.lower():
            report.errors.append(
                f"{rw}: old_subject is '{r['old_subject']}' but lesson {r['lesson_number']} is '{lesson.subject.name}'"
            )
        as_dict = {
            "subject": lesson.subject.name,
            "teacher": lesson.teacher.full_name if lesson.teacher else None,
            "room": lesson.room.name if lesson.room else None,
        }
        if r["status"] == "replaced" and not _changes(r, as_dict):
            report.errors.append(f"{rw}: the replacement changes nothing (same subject, teacher and room)")


def referenced_names(bundle: dict) -> dict[str, set[str]]:
    names: dict[str, set[str]] = {k: set() for k in directory.KINDS}
    for k in directory.KINDS:
        names[k].update(bundle.get(k, []))
    for day in bundle.get("schedules", []):
        names["classes"].add(day["class"])
        for lesson in day.get("lessons", []):
            names["subjects"].add(lesson["subject"])
            if lesson.get("teacher"):
                names["teachers"].add(lesson["teacher"])
            if lesson.get("room"):
                names["rooms"].add(lesson["room"])
        for r in day.get("replacements", []):
            for key, kind_name in (("new_subject", "subjects"), ("new_teacher", "teachers"), ("new_room", "rooms")):
                if r.get(key):
                    names[kind_name].add(r[key])
    return names


async def _new_directory_items(session: AsyncSession, bundle: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for kind_name, names in referenced_names(bundle).items():
        k = directory.KINDS[kind_name]
        col = getattr(k.model, k.field)
        existing = {n.lower() for n in (await session.scalars(select(col))).all()}
        unique_new = {}
        for name in names:
            clean = " ".join(name.split())
            if clean.lower() not in existing:
                unique_new.setdefault(clean.lower(), clean)
        out[kind_name] = set(unique_new.values())
    return out
