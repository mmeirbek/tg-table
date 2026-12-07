"""The bot driven by real Telegram updates through the real dispatcher; only the network is fake."""

from datetime import timedelta

from sqlalchemy.exc import OperationalError

from bot.keyboards import LangCB, PickCB, RoleCB, SettingsCB
from core import timeutil
from database.base import tx
from database.models import User
from services import replacements, users
from tests.helpers import import_obj, make_user, school_days


async def get_user(tid: int) -> User:
    async with tx() as s:
        return await users.get_by_telegram_id(s, tid)


async def test_registration_as_student_is_saved(driver, telegram, today):
    await import_obj(school_days(today))
    await driver.send(7, "/start")
    first = telegram.sent_messages(7)[0]
    assert "Тілді таңдаңыз" in first.text and "Choose your language" in first.text
    assert [b[0].text for b in first.reply_markup.inline_keyboard] == ["🇰🇿 Қазақша", "🇷🇺 Русский", "🇬🇧 English"]

    await driver.press(7, LangCB(code="en", then="role").pack())
    assert "Who are you?" in telegram.sent(7)[-1]
    await driver.press(7, RoleCB(role="student").pack())
    assert telegram.sent(7)[-1] == "Choose your class:"
    await driver.press(7, PickCB(kind="class", id=2).pack())

    user = await get_user(7)
    assert (user.language, user.role, user.class_id, user.is_registered) == ("en", "student", 2, True)
    menu = telegram.sent_messages(7)[-1].reply_markup.keyboard
    assert [[b.text for b in row] for row in menu] == [
        ["📅 Today", "➡️ Tomorrow"], ["🗓 This week", "🔄 Replacements"], ["⚙️ Settings"]
    ]


async def test_registration_as_teacher(driver, telegram, today):
    await import_obj(school_days(today))
    await driver.send(8, "/start")
    await driver.press(8, LangCB(code="kk", then="role").pack())
    await driver.press(8, RoleCB(role="teacher").pack())
    assert telegram.sent(8)[-1] == "Өз профиліңізді таңдаңыз:"
    await driver.press(8, PickCB(kind="teacher", id=2).pack())
    user = await get_user(8)
    assert (user.role, user.teacher_id) == ("teacher", 2)


async def test_registration_without_classes_explains_what_to_do(driver, telegram):
    await driver.send(9, "/start")
    await driver.press(9, LangCB(code="ru", then="role").pack())
    await driver.press(9, RoleCB(role="student").pack())
    assert "Классы ещё не добавлены" in telegram.sent(9)[-1]


async def test_today_shows_subject_teacher_room_time_and_replacements(driver, telegram, today):
    await import_obj(school_days(today))
    await make_user(10, "student", "10A")
    async with tx() as s:
        await replacements.create_replacement(s, class_id=1, day=today, lesson_number=2, status="replaced",
                                              new_teacher_id=3, reason="Sick")
    await driver.send(10, "📅 Сегодня")
    text = telegram.sent(10)[-1]
    assert "08:30–09:15 Mathematics" in text and "John Smith" in text and "204" in text
    assert "ЗАМЕНА" in text and "Mark Twain" in text and "было: Chemistry, Anna Lee, 301" in text
    assert "History" not in text  # 10B's lesson


async def test_week_and_tomorrow_and_replacements_buttons(driver, telegram, today):
    await import_obj(school_days(today))
    await make_user(11, "student", "10A", lang="en")
    await driver.send(11, "➡️ Tomorrow")
    assert "No lessons" in telegram.sent(11)[-1]
    await driver.send(11, "🗓 This week")
    week = "\n".join(telegram.sent(11)[-2:])
    start, _ = timeutil.week_bounds(today)
    if today.weekday() != 6:
        assert "Mathematics" in week
    assert f"{start:%d.%m.%Y}" in week
    await driver.send(11, "🔄 Replacements")
    assert "No replacements affecting you" in telegram.sent(11)[-1]


async def test_settings_toggle_reminders_and_change_language(driver, telegram, today):
    await import_obj(school_days(today))
    await make_user(12, "student", "10A")
    await driver.send(12, "⚙️ Настройки")
    assert "Напоминания: включены" in telegram.sent(12)[-1]
    await driver.press(12, SettingsCB(action="reminders").pack())
    assert (await get_user(12)).reminders_enabled is False
    await driver.press(12, LangCB(code="kk", then="menu").pack())
    assert (await get_user(12)).language == "kk"
    assert telegram.sent_messages(12)[-1].reply_markup.keyboard[0][0].text == "📅 Бүгін"


async def test_unregistered_user_is_sent_to_start(driver, telegram):
    await driver.send(13, "📅 Today")
    assert telegram.sent(13)[-1] == "Сначала пройдите регистрацию: /start"


async def test_stale_class_button_does_not_crash(driver, telegram, today):
    await import_obj(school_days(today))
    await driver.send(14, "/start")
    await driver.press(14, LangCB(code="ru", then="role").pack())
    await driver.press(14, PickCB(kind="class", id=999).pack())
    answer = [c for c in telegram.calls if type(c).__name__ == "AnswerCallbackQuery"][-1]
    assert "больше недоступен" in answer.text
    assert (await get_user(14)).class_id is None


async def test_database_outage_gets_a_polite_answer(driver, telegram, monkeypatch):
    from bot import middlewares

    class Down:
        async def __aenter__(self):
            raise OperationalError("SELECT 1", {}, ConnectionRefusedError())

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(middlewares, "tx", lambda: Down())
    await driver.send(15, "/start")
    assert telegram.sent(15) == ["Сервис временно недоступен. Попробуйте ещё раз через несколько минут."]


async def test_teacher_sees_lessons_across_classes(driver, telegram, today):
    await import_obj(school_days(today + timedelta(days=1)))
    await make_user(16, "teacher", "Anna Lee", lang="en")
    await driver.send(16, "➡️ Tomorrow")
    text = telegram.sent(16)[-1]
    assert "Chemistry · 10A" in text and "Chemistry · 10B" in text
