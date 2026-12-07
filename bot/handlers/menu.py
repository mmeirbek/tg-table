"""Main menu: today, tomorrow, week, replacements, settings."""

from datetime import date, timedelta
from html import escape

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.keyboards import SettingsCB, language_kb, main_menu_kb, role_kb, settings_kb
from core import timeutil
from core.i18n import LANGUAGE_NAMES, TEXTS, all_variants, t
from database.models import User
from services import formatting, schedule, users

router = Router(name="menu")


def _title_suffix(user: User) -> str:
    if user.role == "student" and user.school_class:
        return f" — {user.school_class.name}"
    if user.role == "teacher" and user.teacher:
        return f" — {user.teacher.full_name}"
    return ""


async def _send(message: Message, text: str, lang: str) -> None:
    for part in formatting.split_message(text):
        await message.answer(part, reply_markup=main_menu_kb(lang))


async def _require_registered(message: Message, user: User | None) -> bool:
    if user is None or not user.is_registered:
        await message.answer(t("need_registration", user.language if user else None))
        return False
    return True


async def _show_day(message: Message, session: AsyncSession, user: User, day: date) -> None:
    entries = await schedule.schedule_for_user(session, user, day, day)
    text = formatting.format_day(
        day, entries, user.language, show_class=user.role == "teacher", title_suffix=_title_suffix(user)
    )
    await _send(message, text, user.language)


@router.message(F.text.in_(all_variants("menu_today")))
async def today(message: Message, session: AsyncSession, user: User | None) -> None:
    if await _require_registered(message, user):
        await _show_day(message, session, user, timeutil.today())


@router.message(F.text.in_(all_variants("menu_tomorrow")))
async def tomorrow(message: Message, session: AsyncSession, user: User | None) -> None:
    if await _require_registered(message, user):
        await _show_day(message, session, user, timeutil.today() + timedelta(days=1))


@router.message(F.text.in_(all_variants("menu_week")))
async def week(message: Message, session: AsyncSession, user: User | None) -> None:
    if not await _require_registered(message, user):
        return
    lang = user.language
    start, end = timeutil.week_bounds(timeutil.today())
    entries = await schedule.schedule_for_user(session, user, start, end)
    if not entries:
        await _send(message, t("no_lessons_week", lang), lang)
        return
    grouped = formatting.by_day(entries)
    days = [
        formatting.format_day(
            start + timedelta(days=i),
            grouped.get(start + timedelta(days=i), []),
            lang,
            show_class=user.role == "teacher",
            title_suffix=_title_suffix(user) if i == 0 else "",
        )
        for i in range((end - start).days + 1)
    ]
    await _send(message, "\n\n".join(days), lang)


@router.message(F.text.in_(all_variants("menu_replacements")))
async def upcoming_replacements(message: Message, session: AsyncSession, user: User | None) -> None:
    if not await _require_registered(message, user):
        return
    lang = user.language
    start = timeutil.today()
    entries = [
        e
        for e in await schedule.schedule_for_user(session, user, start, start + timedelta(days=7))
        if e.status != "normal"
    ]
    if not entries:
        await _send(message, t("no_replacements", lang), lang)
        return
    lines = [f"<b>{t('replacements_title', lang)}</b>"]
    for day, day_entries in sorted(formatting.by_day(entries).items()):
        lines.append(f"\n📅 <b>{formatting.day_title(day, lang)}</b>")
        lines += [formatting.format_entry(e, lang, show_class=user.role == "teacher") for e in day_entries]
    await _send(message, "\n".join(lines), lang)


def _settings_text(user: User) -> str:
    lang = user.language
    if user.role == "student":
        target = f"{t('class_label', lang)}: {escape(user.school_class.name) if user.school_class else '—'}"
        role = t("role_student", lang)
    else:
        target = f"{t('teacher_label', lang)}: {escape(user.teacher.full_name) if user.teacher else '—'}"
        role = t("role_teacher", lang)
    return t(
        "settings_title",
        lang,
        language=LANGUAGE_NAMES[lang],
        role=role,
        target=target,
        reminders=t("on" if user.reminders_enabled else "off", lang),
    )


@router.message(F.text.in_(all_variants("menu_settings")))
async def settings(message: Message, user: User | None) -> None:
    if await _require_registered(message, user):
        await message.answer(_settings_text(user), reply_markup=settings_kb(user.language, user.reminders_enabled))


@router.callback_query(SettingsCB.filter())
async def on_settings(query: CallbackQuery, callback_data: SettingsCB, session: AsyncSession, user: User | None) -> None:
    if user is None or not user.is_registered:
        await query.answer(t("need_registration", user.language if user else None), show_alert=True)
        return
    lang = user.language
    await query.answer()
    if callback_data.action == "lang":
        choose = "\n".join(TEXTS["choose_language"][code] for code in LANGUAGE_NAMES)
        await query.message.edit_text(choose, reply_markup=language_kb(then="menu"))
    elif callback_data.action == "profile":
        await query.message.edit_text(t("choose_role", lang), reply_markup=role_kb(lang))
    elif callback_data.action == "reminders":
        on = await users.toggle_reminders(session, user)
        await query.message.edit_text(_settings_text(user), reply_markup=settings_kb(lang, on))
        await query.message.answer(t("reminders_now_on" if on else "reminders_now_off", lang))


@router.callback_query(F.data)
async def on_unknown_callback(query: CallbackQuery, user: User | None) -> None:
    await query.answer(t("stale_choice", user.language if user else None), show_alert=True)


@router.message()
async def fallback(message: Message, user: User | None) -> None:
    if user is None or not user.is_registered:
        await message.answer(t("need_registration", user.language if user else None))
        return
    await message.answer(t("unknown_command", user.language), reply_markup=main_menu_kb(user.language))

