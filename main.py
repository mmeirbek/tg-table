"""Starts everything: waits for PostgreSQL, applies migrations, then runs bot, admin panel and scheduler."""

import asyncio
import logging
import sys

import uvicorn
from aiogram.exceptions import TelegramUnauthorizedError

from admin.app import create_app
from bot.setup import create_bot, create_dispatcher, set_commands
from core import timeutil
from core.config import get_settings
from core.logging import setup_logging
from database.base import dispose_engine, init_engine, wait_for_db
from database.migrate import run_migrations
from scheduler.jobs import create_scheduler, reminder_due_now, send_evening_reminders
from services import notifications

log = logging.getLogger("tg_table")


async def run_bot(bot, dp) -> None:
    """Polls Telegram; a wrong token stops the app, anything else (network, Telegram outage) is retried."""
    delay = 5
    while True:
        try:
            await set_commands(bot)
            await dp.start_polling(bot, handle_signals=False, allowed_updates=dp.resolve_used_update_types())
            return
        except TelegramUnauthorizedError:
            log.critical("Telegram rejected BOT_TOKEN. Copy the token from @BotFather into .env and restart.")
            raise
        except Exception as exc:
            log.error("Telegram is unreachable (%s); retrying in %ds", exc.__class__.__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 300)


async def serve() -> int:
    settings = get_settings()
    init_engine(settings.database_url)

    server = uvicorn.Server(
        uvicorn.Config(create_app(), host=settings.admin_host, port=settings.admin_port, log_config=None, access_log=False)
    )
    tasks = {asyncio.create_task(server.serve(), name="admin")}

    bot = None
    if settings.run_bot:
        bot = create_bot(settings.bot_token, settings.telegram_api_url)
        notifications.set_sender(notifications.NotificationSender(bot))
        tasks.add(asyncio.create_task(run_bot(bot, create_dispatcher()), name="bot"))
    else:
        log.warning("RUN_BOT=false: the bot is not started and notifications stay queued")

    scheduler = create_scheduler()
    scheduler.start()
    notifications.kick()  # anything queued before a restart
    if reminder_due_now(timeutil.now()):
        asyncio.create_task(send_evening_reminders())  # catch up; dedupe keys prevent repeats
    log.info("TG Table is running: admin panel on http://localhost:%d", settings.admin_port)

    exit_code = 0
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.exception() is not None:
                log.error("%s stopped with an error: %r", task.get_name(), task.exception())
                exit_code = 1
    finally:
        server.should_exit = True
        scheduler.shutdown(wait=False)
        for task in tasks:
            if task.get_name() == "bot":
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        notifications.set_sender(None)
        if bot is not None:
            await bot.session.close()
        await dispose_engine()
    return exit_code


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    problems = settings.problems()
    if problems:
        for p in problems:
            log.critical(p)
        sys.exit(2)
    try:
        asyncio.run(wait_for_db(settings.database_url, attempts=settings.db_connect_attempts))
    except Exception:
        log.critical("Cannot reach PostgreSQL at the configured DATABASE_URL; giving up")
        sys.exit(3)
    run_migrations(settings.database_url)
    log.info("Database schema is up to date")
    sys.exit(asyncio.run(serve()))


if __name__ == "__main__":
    main()
