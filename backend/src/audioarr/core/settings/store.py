"""Reads and writes the settings in the database."""

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

from pydantic import SecretStr, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.crypto import SecretCipher, SecretDecryptionError
from audioarr.core.settings.destinations import moved_secrets
from audioarr.core.settings.schema import AppSettings, SettingsSection, section_classes
from audioarr.db.models import Setting
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)


class SettingsError(Exception):
    """Base class. Messages name sections and fields, never values."""


class UnknownSettingError(SettingsError):
    """The section or field does not exist."""


class InvalidSettingError(SettingsError):
    """A value was refused. ``errors`` maps field names to the reason."""

    def __init__(self, section: str, errors: Mapping[str, str]) -> None:
        self.section = section
        self.errors = dict(errors)
        details = "; ".join(f"{field}: {reason}" for field, reason in self.errors.items())
        super().__init__(f"invalid settings for {section}: {details}")


class SettingsStore:
    """Settings from the database, with secrets decrypted only in memory.

    ``load()`` once at start, then ``current`` gives the settings without touching the
    database. Every secret that is loaded or saved is registered for log redaction.
    """

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], cipher: SecretCipher
    ) -> None:
        self._session_factory = session_factory
        self._cipher = cipher
        self._sections = section_classes()
        self._current: AppSettings | None = None
        self._write_lock = asyncio.Lock()

    @property
    def current(self) -> AppSettings:
        if self._current is None:
            raise RuntimeError("settings are not loaded yet, call load() first")
        return self._current

    async def load(self) -> AppSettings:
        async with self._session_factory() as session:
            rows = (await session.scalars(select(Setting))).all()

        stored: dict[str, dict[str, Any]] = {name: {} for name in self._sections}
        for row in rows:
            section_name, _, field = row.key.partition(".")
            section_class = self._sections.get(section_name)
            if section_class is None or field not in section_class.model_fields:
                # Left over from another version. Kept in the database, ignored here.
                continue
            value = self._read_value(row, secret=field in section_class.secret_fields())
            if value is not _UNREADABLE:
                stored[section_name][field] = value

        sections = {
            name: _build_section(section_class, stored[name])
            for name, section_class in self._sections.items()
        }
        self._current = AppSettings(**sections)
        return self._current

    def preview(self, section: str, changes: Mapping[str, Any]) -> SettingsSection:
        """The section as ``update`` would store it, without storing anything.

        Used to test a connection with values from a form that is not saved yet. Same rules
        as ``update``: fields that are not mentioned keep their stored value, and a stored
        secret does not go along to another server.
        """
        return self._merge(section, changes)

    async def update(self, section: str, changes: Mapping[str, Any]) -> SettingsSection:
        """Change some fields of one section and return the section as it is afterwards.

        Fields that are not mentioned keep their value. For a secret, ``None`` or an empty
        string removes the stored value. A new address of another server needs the secret
        again (``destinations.py``), else ``InvalidSettingError`` names it.
        """
        self._check_fields(section, changes)
        async with self._write_lock:
            if self._current is None:
                await self.load()
            after = self._merge(section, changes)
            secrets = type(after).secret_fields()

            plain = after.model_dump(mode="json")
            async with self._session_factory() as session:
                for field in changes:
                    key = f"{section}.{field}"
                    if field in secrets:
                        secret: SecretStr | None = getattr(after, field)
                        if secret is None:
                            await session.execute(delete(Setting).where(Setting.key == key))
                            continue
                        register_secret(secret.get_secret_value())
                        value = self._cipher.encrypt(secret.get_secret_value())
                    else:
                        value = json.dumps(plain[field], ensure_ascii=False)
                    await session.merge(Setting(key=key, value=value, is_secret=field in secrets))
                await session.commit()

            self._current = self.current.model_copy(update={section: after})
            logger.info("Settings changed: %s (%s)", section, ", ".join(sorted(changes)))
            return after

    def _check_fields(self, section: str, changes: Mapping[str, Any]) -> type[SettingsSection]:
        section_class = self._sections.get(section)
        if section_class is None:
            raise UnknownSettingError(f"unknown settings section: {section}")
        unknown = sorted(set(changes) - set(section_class.model_fields))
        if unknown:
            raise UnknownSettingError(f"unknown settings in {section}: {', '.join(unknown)}")
        return section_class

    def _merge(self, section: str, changes: Mapping[str, Any]) -> SettingsSection:
        section_class = self._check_fields(section, changes)
        secrets = section_class.secret_fields()
        before: SettingsSection = getattr(self.current, section)
        merged = {name: getattr(before, name) for name in section_class.model_fields}
        for field, value in changes.items():
            merged[field] = _clean_secret(value) if field in secrets else value
        try:
            after = section_class.model_validate(merged)
        except ValidationError as exc:
            raise InvalidSettingError(section, _reasons(exc)) from None
        if refused := moved_secrets(before, after, changes):
            raise InvalidSettingError(section, refused)
        return after

    def _read_value(self, row: Setting, *, secret: bool) -> Any:
        if secret != row.is_secret:
            # A field changed its kind between versions. Never guess with secrets.
            logger.warning("Setting %s ignored: stored in the wrong form", row.key)
            return _UNREADABLE
        if secret:
            try:
                plaintext = self._cipher.decrypt(row.value)
            except SecretDecryptionError:
                logger.warning(
                    "Setting %s cannot be decrypted with the current key file and counts as "
                    "not set. Enter it again in the settings.",
                    row.key,
                )
                return _UNREADABLE
            register_secret(plaintext)
            return SecretStr(plaintext)
        try:
            return json.loads(row.value)
        except ValueError:
            logger.warning("Setting %s ignored: not valid JSON", row.key)
            return _UNREADABLE


_UNREADABLE = object()


def _build_section(
    section_class: type[SettingsSection], stored: Mapping[str, Any]
) -> SettingsSection:
    try:
        return section_class.model_validate(dict(stored))
    except ValidationError:
        pass
    # Something stored does not fit any more (for example after an update). Keep every field
    # that is still valid and fall back to the default for the rest, instead of not starting.
    accepted: dict[str, Any] = {}
    for field, value in stored.items():
        try:
            section_class.model_validate({**accepted, field: value})
        except ValidationError:
            logger.warning(
                "Setting %s.%s ignored: the stored value is not valid any more",
                section_class.section,
                field,
            )
        else:
            accepted[field] = value
    return section_class.model_validate(accepted)


def _clean_secret(value: Any) -> Any:
    """Pasted tokens often carry whitespace. Empty means: remove the secret."""
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    if isinstance(value, str):
        return value.strip() or None
    return value


def _reasons(exc: ValidationError) -> dict[str, str]:
    # Only field names and messages: the rejected input could be a credential.
    reasons: dict[str, str] = {}
    for error in exc.errors(include_input=False, include_context=False, include_url=False):
        field = ".".join(str(part) for part in error["loc"]) or "?"
        reasons.setdefault(field, error["msg"])
    return reasons
