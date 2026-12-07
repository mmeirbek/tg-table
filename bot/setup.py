import logging
from functools import cache

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, ErrorEvent

from bot.handlers import menu, registration
from bot.middlewares import DbSessionMiddleware

log = logging.getLogger(__name__)


def create_bot(token: str, api_url: str = "", **kwargs) -> Bot:
    if api_url and "session" not in kwargs:
        kwargs["session"] = AiohttpSession(api=TelegramAPIServer.from_base(api_url))
    return Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML), **kwargs)


@cache  # the routers are module-level and can be attached to one dispatcher only
def create_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    middleware = DbSessionMiddleware()
    dp.message.middleware(middleware)
    dp.callback_query.middleware(middleware)
    dp.include_router(registration.router)
    dp.include_router(menu.router)  # last: it holds the fallbacks

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.error("Unhandled error in update %s", event.update.update_id, exc_info=event.exception)
        return True

    return dp


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands([BotCommand(command="start", description="Start / Бастау / Начать")])
