from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from core.i18n import LANGUAGE_NAMES, t

PAGE_SIZE = 12


class LangCB(CallbackData, prefix="lang"):
    code: str
    then: str  # "role" during registration, "menu" when changed from settings


class RoleCB(CallbackData, prefix="role"):
    role: str


class PickCB(CallbackData, prefix="pick"):
    kind: str  # "class" | "teacher"
    id: int


class PageCB(CallbackData, prefix="page"):
    kind: str
    page: int


class SettingsCB(CallbackData, prefix="set"):
    action: str  # "lang" | "profile" | "reminders"


def language_kb(then: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=name, callback_data=LangCB(code=code, then=then).pack())]
            for code, name in LANGUAGE_NAMES.items()
        ]
    )


def role_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("role_student", lang), callback_data=RoleCB(role="student").pack())],
            [InlineKeyboardButton(text=t("role_teacher", lang), callback_data=RoleCB(role="teacher").pack())],
        ]
    )


def pick_kb(kind: str, items: list[tuple[int, str]], page: int) -> InlineKeyboardMarkup:
    """Paged list of classes or teachers; classes go three to a row."""
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 0), pages - 1)
    chunk = items[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    per_row = 3 if kind == "class" else 1
    rows = [
        [
            InlineKeyboardButton(text=name, callback_data=PickCB(kind=kind, id=item_id).pack())
            for item_id, name in chunk[i : i + per_row]
        ]
        for i in range(0, len(chunk), per_row)
    ]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=PageCB(kind=kind, page=page - 1).pack()))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=PageCB(kind=kind, page=page).pack()))
        if page < pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=PageCB(kind=kind, page=page + 1).pack()))
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu_kb(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t("menu_today", lang)), KeyboardButton(text=t("menu_tomorrow", lang))],
            [KeyboardButton(text=t("menu_week", lang)), KeyboardButton(text=t("menu_replacements", lang))],
            [KeyboardButton(text=t("menu_settings", lang))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def settings_kb(lang: str, reminders_on: bool) -> InlineKeyboardMarkup:
    toggle = "settings_reminders_off" if reminders_on else "settings_reminders_on"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("settings_language", lang), callback_data=SettingsCB(action="lang").pack())],
            [InlineKeyboardButton(text=t("settings_profile", lang), callback_data=SettingsCB(action="profile").pack())],
            [InlineKeyboardButton(text=t(toggle, lang), callback_data=SettingsCB(action="reminders").pack())],
        ]
    )
