"""Every text the bot sends, in Kazakh, Russian and English."""

DEFAULT_LANGUAGE = "ru"
LANGUAGE_NAMES = {"kk": "🇰🇿 Қазақша", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}

TEXTS: dict[str, dict[str, str]] = {
    "choose_language": {
        "kk": "Тілді таңдаңыз:",
        "ru": "Выберите язык:",
        "en": "Choose your language:",
    },
    "welcome": {
        "kk": "Сәлем! Мен мектеп кестесі мен ауыстыруларын көрсететін TG Table ботымын.",
        "ru": "Привет! Я TG Table — бот школьного расписания и замен.",
        "en": "Hi! I am TG Table, the bot for the school timetable and lesson replacements.",
    },
    "choose_role": {
        "kk": "Сіз кімсіз?",
        "ru": "Кто вы?",
        "en": "Who are you?",
    },
    "role_student": {"kk": "🎒 Оқушы", "ru": "🎒 Ученик", "en": "🎒 Student"},
    "role_teacher": {"kk": "👩‍🏫 Мұғалім", "ru": "👩‍🏫 Учитель", "en": "👩‍🏫 Teacher"},
    "choose_class": {
        "kk": "Сыныбыңызды таңдаңыз:",
        "ru": "Выберите свой класс:",
        "en": "Choose your class:",
    },
    "choose_teacher": {
        "kk": "Өз профиліңізді таңдаңыз:",
        "ru": "Выберите свой профиль:",
        "en": "Choose your profile:",
    },
    "no_classes": {
        "kk": "Әзірге сыныптар қосылмаған. Әкімші кестені жүктегеннен кейін /start басыңыз.",
        "ru": "Классы ещё не добавлены. Нажмите /start после того, как администратор загрузит расписание.",
        "en": "No classes have been added yet. Press /start once the administrator uploads the timetable.",
    },
    "no_teachers": {
        "kk": "Әзірге мұғалімдер қосылмаған. Әкімші кестені жүктегеннен кейін /start басыңыз.",
        "ru": "Учителя ещё не добавлены. Нажмите /start после того, как администратор загрузит расписание.",
        "en": "No teachers have been added yet. Press /start once the administrator uploads the timetable.",
    },
    "registered_student": {
        "kk": "Сақталды! Сынып: {name}. Төмендегі мәзірді пайдаланыңыз.",
        "ru": "Сохранено! Класс: {name}. Пользуйтесь меню ниже.",
        "en": "Saved! Class: {name}. Use the menu below.",
    },
    "registered_teacher": {
        "kk": "Сақталды! Профиль: {name}. Төмендегі мәзірді пайдаланыңыз.",
        "ru": "Сохранено! Профиль: {name}. Пользуйтесь меню ниже.",
        "en": "Saved! Profile: {name}. Use the menu below.",
    },
    "need_registration": {
        "kk": "Алдымен тіркеліңіз: /start",
        "ru": "Сначала пройдите регистрацию: /start",
        "en": "Please register first: /start",
    },
    "menu_today": {"kk": "📅 Бүгін", "ru": "📅 Сегодня", "en": "📅 Today"},
    "menu_tomorrow": {"kk": "➡️ Ертең", "ru": "➡️ Завтра", "en": "➡️ Tomorrow"},
    "menu_week": {"kk": "🗓 Апта", "ru": "🗓 Неделя", "en": "🗓 This week"},
    "menu_replacements": {"kk": "🔄 Ауыстырулар", "ru": "🔄 Замены", "en": "🔄 Replacements"},
    "menu_settings": {"kk": "⚙️ Баптаулар", "ru": "⚙️ Настройки", "en": "⚙️ Settings"},
    "main_menu": {"kk": "Негізгі мәзір", "ru": "Главное меню", "en": "Main menu"},
    "no_lessons": {"kk": "Сабақ жоқ", "ru": "Уроков нет", "en": "No lessons"},
    "no_lessons_week": {
        "kk": "Бұл аптаға кесте әлі жүктелмеген.",
        "ru": "Расписание на эту неделю ещё не загружено.",
        "en": "The timetable for this week has not been uploaded yet.",
    },
    "no_replacements": {
        "kk": "Алдағы 7 күнде сізге қатысты ауыстыру жоқ.",
        "ru": "В ближайшие 7 дней замен, касающихся вас, нет.",
        "en": "No replacements affecting you in the next 7 days.",
    },
    "replacements_title": {
        "kk": "🔄 Алдағы ауыстырулар",
        "ru": "🔄 Ближайшие замены",
        "en": "🔄 Upcoming replacements",
    },
    "teacher_label": {"kk": "Мұғалім", "ru": "Учитель", "en": "Teacher"},
    "room_label": {"kk": "Кабинет", "ru": "Кабинет", "en": "Room"},
    "class_label": {"kk": "Сынып", "ru": "Класс", "en": "Class"},
    "homework_label": {"kk": "Үй тапсырмасы", "ru": "Домашнее задание", "en": "Homework"},
    "status_replaced": {"kk": "АУЫСТЫРУ", "ru": "ЗАМЕНА", "en": "REPLACEMENT"},
    "status_cancelled": {"kk": "САБАҚ БОЛМАЙДЫ", "ru": "УРОК ОТМЕНЁН", "en": "LESSON CANCELLED"},
    "status_removed": {
        "kk": "сізден басқа мұғалімге берілді",
        "ru": "передан другому учителю",
        "en": "given to another teacher",
    },
    "was": {"kk": "бұрын", "ru": "было", "en": "was"},
    "reason": {"kk": "Себеп", "ru": "Причина", "en": "Reason"},
    "notify_replacement": {
        "kk": "🔔 <b>Кестеде өзгеріс</b>",
        "ru": "🔔 <b>Изменение в расписании</b>",
        "en": "🔔 <b>Timetable change</b>",
    },
    "notify_revoked": {
        "kk": "↩️ <b>Ауыстыру тоқтатылды</b> — сабақ кесте бойынша өтеді.",
        "ru": "↩️ <b>Замена отменена</b> — урок пройдёт по обычному расписанию.",
        "en": "↩️ <b>Replacement withdrawn</b> — the lesson follows the normal timetable.",
    },
    "reminder_title": {
        "kk": "🌙 Ертеңгі сабақтар",
        "ru": "🌙 Уроки на завтра",
        "en": "🌙 Tomorrow's lessons",
    },
    "reminder_no_homework": {
        "kk": "Үй тапсырмасы көрсетілмеген.",
        "ru": "Домашнее задание не указано.",
        "en": "No homework listed.",
    },
    "settings_title": {
        "kk": "⚙️ Баптаулар\nТіл: {language}\nРөл: {role}\n{target}\nЕскертулер: {reminders}",
        "ru": "⚙️ Настройки\nЯзык: {language}\nРоль: {role}\n{target}\nНапоминания: {reminders}",
        "en": "⚙️ Settings\nLanguage: {language}\nRole: {role}\n{target}\nReminders: {reminders}",
    },
    "settings_language": {"kk": "🌐 Тілді өзгерту", "ru": "🌐 Сменить язык", "en": "🌐 Change language"},
    "settings_profile": {
        "kk": "👤 Рөл / сыныпты өзгерту",
        "ru": "👤 Сменить роль / класс",
        "en": "👤 Change role / class",
    },
    "settings_reminders_on": {
        "kk": "🔔 Ескертулерді қосу",
        "ru": "🔔 Включить напоминания",
        "en": "🔔 Turn reminders on",
    },
    "settings_reminders_off": {
        "kk": "🔕 Ескертулерді өшіру",
        "ru": "🔕 Отключить напоминания",
        "en": "🔕 Turn reminders off",
    },
    "on": {"kk": "қосулы", "ru": "включены", "en": "on"},
    "off": {"kk": "өшірулі", "ru": "отключены", "en": "off"},
    "reminders_now_on": {
        "kk": "Ескертулер қосылды: жексенбі–бейсенбі күндері 21:00-де.",
        "ru": "Напоминания включены: с воскресенья по четверг в 21:00.",
        "en": "Reminders are on: Sunday to Thursday at 21:00.",
    },
    "reminders_now_off": {
        "kk": "Ескертулер өшірілді.",
        "ru": "Напоминания отключены.",
        "en": "Reminders are off.",
    },
    "prev": {"kk": "⬅️", "ru": "⬅️", "en": "⬅️"},
    "next": {"kk": "➡️", "ru": "➡️", "en": "➡️"},
    "db_unavailable": {
        "kk": "Сервис уақытша қолжетімсіз. Бірнеше минуттан кейін қайталап көріңіз.",
        "ru": "Сервис временно недоступен. Попробуйте ещё раз через несколько минут.",
        "en": "The service is temporarily unavailable. Please try again in a few minutes.",
    },
    "unknown_command": {
        "kk": "Төмендегі мәзір батырмаларын пайдаланыңыз.",
        "ru": "Пользуйтесь кнопками меню ниже.",
        "en": "Please use the menu buttons below.",
    },
    "stale_choice": {
        "kk": "Бұл таңдау енді жоқ. /start арқылы қайта бастаңыз.",
        "ru": "Этот вариант больше недоступен. Начните заново: /start",
        "en": "That option is no longer available. Start again: /start",
    },
}

WEEKDAYS = {
    "kk": ["Дүйсенбі", "Сейсенбі", "Сәрсенбі", "Бейсенбі", "Жұма", "Сенбі", "Жексенбі"],
    "ru": ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
}


def lang_or_default(lang: str | None) -> str:
    return lang if lang in LANGUAGE_NAMES else DEFAULT_LANGUAGE


def t(key: str, lang: str | None, **kwargs: object) -> str:
    text = TEXTS[key][lang_or_default(lang)]
    return text.format(**kwargs) if kwargs else text


def all_variants(key: str) -> set[str]:
    return set(TEXTS[key].values())
