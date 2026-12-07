import hashlib
from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str = ""
    run_bot: bool = True
    telegram_api_url: str = ""  # only for a self-hosted Bot API server

    admin_username: str = "admin"
    admin_password: str = ""
    secret_key: str = ""
    admin_host: str = "0.0.0.0"
    admin_port: int = 8000
    cookie_secure: bool = False
    session_max_age: int = 12 * 3600

    database_url: str = "postgresql+asyncpg://tgtable:tgtable@localhost:5432/tgtable"
    db_connect_attempts: int = 30

    timezone: str = "Asia/Aqtau"
    reminder_hour: int = 21
    reminder_minute: int = 0

    log_level: str = "INFO"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def session_secret(self) -> str:
        # Without an explicit SECRET_KEY, derive one from secrets the owner already set,
        # so sessions survive restarts and a password change logs everyone out.
        if self.secret_key:
            return self.secret_key
        seed = f"tg-table:{self.bot_token}:{self.admin_username}:{self.admin_password}"
        return hashlib.sha256(seed.encode()).hexdigest()

    def problems(self) -> list[str]:
        out = []
        if self.run_bot and not self.bot_token:
            out.append("BOT_TOKEN is empty: put the token from @BotFather into .env")
        if not self.admin_password:
            out.append("ADMIN_PASSWORD is empty: set an administrator password in .env")
        elif len(self.admin_password) < 8:
            out.append("ADMIN_PASSWORD must be at least 8 characters")
        try:
            ZoneInfo(self.timezone)
        except Exception:
            out.append(f"TIMEZONE '{self.timezone}' is not a valid IANA time zone")
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
