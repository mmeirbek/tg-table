from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parent.parent


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "database" / "migrations"))
    cfg.attributes["database_url"] = database_url
    return cfg


def run_migrations(database_url: str) -> None:
    """Create or upgrade every table. Must run outside a running event loop."""
    command.upgrade(alembic_config(database_url), "head")
