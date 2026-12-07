"""Turns schedule entries into Telegram HTML messages."""

from collections import defaultdict
from datetime import date
from html import escape

from core.i18n import WEEKDAYS, lang_or_default, t
from services.schedule import Entry

TELEGRAM_LIMIT = 4000


def day_title(day: date, lang: str) -> str:
    return f"{WEEKDAYS[lang_or_default(lang)][day.weekday()]}, {day:%d.%m.%Y}"


def _time(e: Entry) -> str:
    if e.start_time is None or e.end_time is None:
        return ""
    return f"{e.start_time:%H:%M}–{e.end_time:%H:%M} "


def format_entry(e: Entry, lang: str, *, show_class: bool, show_homework: bool = False) -> str:
    head = f"<b>{e.lesson_number}.</b> {_time(e)}"
    subject = escape(e.subject)
    cls = f" · {escape(e.class_name)}" if show_class else ""
    if e.status == "cancelled":
        lines = [f"{head}<s>{subject}</s>{cls} — ❌ <b>{t('status_cancelled', lang)}</b>"]
    elif e.status == "removed":
        lines = [f"{head}<s>{subject}</s>{cls} — 🔄 {t('status_removed', lang)}"]
        if e.teacher:
            lines.append(f"    👤 {escape(e.teacher)}")
    else:
        mark = f" — 🔄 <b>{t('status_replaced', lang)}</b>" if e.status == "replaced" else ""
        lines = [f"{head}{subject}{cls}{mark}"]
        details = []
        if e.teacher:
            details.append(f"👤 {escape(e.teacher)}")
        if e.room:
            details.append(f"🚪 {escape(e.room)}")
        if details:
            lines.append("    " + " · ".join(details))
        if e.status == "replaced":
            was = [x for x in (e.old_subject, e.old_teacher, e.old_room) if x]
            lines.append(f"    <i>{t('was', lang)}: {escape(', '.join(was))}</i>")
    if e.reason and e.status != "normal":
        lines.append(f"    <i>{t('reason', lang)}: {escape(e.reason)}</i>")
    if show_homework and e.homework and e.status != "cancelled":
        lines.append(f"    📝 {escape(e.homework)}")
    return "\n".join(lines)


def format_day(day: date, entries: list[Entry], lang: str, *, show_class: bool, title_suffix: str = "") -> str:
    out = [f"📅 <b>{day_title(day, lang)}</b>{escape(title_suffix)}"]
    if not entries:
        out.append(t("no_lessons", lang))
    out += [format_entry(e, lang, show_class=show_class, show_homework=True) for e in entries]
    return "\n".join(out)


def by_day(entries: list[Entry]) -> dict[date, list[Entry]]:
    grouped: dict[date, list[Entry]] = defaultdict(list)
    for e in entries:
        grouped[e.date].append(e)
    return grouped


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split at blank lines, then lines, so no part exceeds Telegram's limit."""
    parts: list[str] = []
    current = ""
    for block in text.split("\n"):
        candidate = f"{current}\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        while len(block) > limit:
            parts.append(block[:limit])
            block = block[limit:]
        current = block
    if current:
        parts.append(current)
    return parts or [""]


def format_replacement_notice(e: Entry, lang: str, *, show_class: bool) -> str:
    return "\n".join(
        [
            t("notify_replacement", lang),
            f"📅 {day_title(e.date, lang)}",
            format_entry(e, lang, show_class=show_class),
        ]
    )


def format_revoked_notice(e: Entry, lang: str, *, show_class: bool) -> str:
    return "\n".join(
        [
            t("notify_revoked", lang),
            f"📅 {day_title(e.date, lang)}",
            format_entry(e, lang, show_class=show_class),
        ]
    )


def format_reminder(day: date, entries: list[Entry], lang: str, *, show_class: bool) -> str:
    lines = [f"<b>{t('reminder_title', lang)}</b> — {day_title(day, lang)}"]
    lines += [format_entry(e, lang, show_class=show_class, show_homework=True) for e in entries]
    if not any(e.homework for e in entries if e.status != "cancelled"):
        lines.append(f"\n📝 {t('reminder_no_homework', lang)}")
    return "\n".join(lines)
