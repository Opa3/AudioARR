"""Process-level configuration from environment variables.

Only what is needed before the database is available lives here (port, paths, logging).
Everything else, including all connection settings and tokens, is stored in the database and
edited in the web UI.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_PACKAGE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUDIOARR_", extra="ignore")

    host: str = "0.0.0.0"  # noqa: S104 - the container has to listen on all interfaces
    port: int = Field(default=8585, ge=1, le=65535)

    config_dir: Path = Path("/config")
    """Database, backups and logs. The only directory AudioARR needs write access to at start."""

    arr_dir: Path = Path("/arr")
    """Where ``arr`` mounts its two folders if it may install updates (``docs/updates.md``)."""

    static_dir: Path = _PACKAGE_DIR / "static"
    """Built web UI. Missing directory means the API runs without a UI (development)."""

    forwarded_allow_ips: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("forwarded_allow_ips", "FORWARDED_ALLOW_IPS"),
    )
    """Addresses whose ``X-Forwarded-For`` and ``X-Forwarded-Proto`` count, comma separated,
    ``*`` for all. Without the prefix ``AUDIOARR_``, as uvicorn names it."""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    @property
    def database_path(self) -> Path:
        return self.config_dir / "audioarr.db"

    @property
    def backup_dir(self) -> Path:
        return self.config_dir / "backups"

    @property
    def secret_key_path(self) -> Path:
        """Key that encrypts the tokens stored in the database."""
        return self.config_dir / "secret.key"


@lru_cache
def get_settings() -> Settings:
    return Settings()
