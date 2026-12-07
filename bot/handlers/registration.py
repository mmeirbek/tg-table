"""/start, language, role and class/teacher choice. Each step is saved at once, so a restart loses nothing."""

from html import escape

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.keyboards import LangCB, PageCB, PickCB, RoleCB, language_kb, main_menu_kb, pick_kb, role_kb
from core.errors import ServiceError
from core.i18n import LANGUAGE_NAMES, TEXTS, t
from database.models import User
from services import directory, users

router = Router(name="registration")


def _all_languages(key: str) -> str:
    return "\n".join(TEXTS[key][code] for code in LANGUAGE_NAMES)


@router.message(CommandStart())
async def cmd_start(message: Message, session: AsyncSession) -> None:
    tg = message.from_user
    await users.register(session, tg.id, tg.first_name, tg.username)
    await message.answer(_all_languages("choose_language"), reply_markup=language_kb(then="role"))


@router.callback_query(LangCB.filter())
async def on_language(query: CallbackQuery, callback_data: LangCB, session: AsyncSession, user: User | None) -> None:
    if user is None:
        await query.answer(t("need_registration", None), show_alert=True)
        return
    await users.set_language(session, user, callback_data.code)
    lang = user.language
    await query.answer()
    if callback_data.then == "menu" and user.is_registered:
        await query.message.edit_text(LANGUAGE_NAMES[lang])
        await query.message.answer(t("main_menu", lang), reply_markup=main_menu_kb(lang))
        return
    await query.message.edit_text(f"{t('welcome', lang)}\n\n{t('choose_role', lang)}", reply_markup=role_kb(lang))


async def _items(session: AsyncSession, kind: str) -> list[tuple[int, str]]:
    kind_name = "classes" if kind == "class" else "teachers"
    return [(o.id, directory.display_name(o)) for o in await directory.list_items(session, kind_name)]


@router.callback_query(RoleCB.filter())
async def on_role(query: CallbackQuery, callback_data: RoleCB, session: AsyncSession, user: User | None) -> None:
    if user is None or user.language is None:
        await query.answer(t("need_registration", None), show_alert=True)
        return
    lang = user.language
    kind = "class" if callback_data.role == "student" else "teacher"
    items = await _items(session, kind)
    await query.answer()
    if not items:
        await query.message.edit_text(t("no_classes" if kind == "class" else "no_teachers", lang))
        return
    await users.set_role(session, user, callback_data.role)
    prompt = t("choose_class" if kind == "class" else "choose_teacher", lang)
    await query.message.edit_text(prompt, reply_markup=pick_kb(kind, items, 0))


@router.callback_query(PageCB.filter())
async def on_page(query: CallbackQuery, callback_data: PageCB, session: AsyncSession) -> None:
    items = await _items(session, callback_data.kind)
    await query.answer()
    await query.message.edit_reply_markup(reply_markup=pick_kb(callback_data.kind, items, callback_data.page))


@router.callback_query(PickCB.filter())
async def on_pick(query: CallbackQuery, callback_data: PickCB, session: AsyncSession, user: User | None) -> None:
    if user is None or user.language is None:
        await query.answer(t("need_registration", None), show_alert=True)
        return
    lang = user.language
    try:
        if callback_data.kind == "class":
            obj = await users.set_class(session, user, callback_data.id)
            text = t("registered_student", lang, name=escape(obj.name))
        else:
            obj = await users.set_teacher(session, user, callback_data.id)
            text = t("registered_teacher", lang, name=escape(obj.full_name))
    except ServiceError:
        await query.answer(t("stale_choice", lang), show_alert=True)
        return
    await query.answer()
    await query.message.edit_text(text)
    await query.message.answer(t("main_menu", lang), reply_markup=main_menu_kb(lang))

