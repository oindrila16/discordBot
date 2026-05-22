"""Load and validate configuration from environment variables."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the project root (parent of the bot package)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""

    def __init__(self, messages: list[str]) -> None:
        self.messages = messages
        bullet_list = "\n".join(f"  - {msg}" for msg in messages)
        super().__init__(f"Configuration error(s):\n{bullet_list}")


@dataclass(frozen=True, slots=True)
class Config:
    """Application settings loaded from the environment."""

    token: str
    guild_id: int
    verified_role_name: str
    welcome_channel_id: int
    log_channel_id: int
    member_channel_id: int | None
    verify_cooldown_seconds: int
    verification_timeout_minutes: int
    database_path: str
    auto_setup_channel_permissions: bool


def _get_raw(name: str) -> str:
    return os.getenv(name, "").strip()


def _require_string(name: str, errors: list[str]) -> str | None:
    value = _get_raw(name)
    if not value:
        errors.append(f"{name} is required but missing or empty.")
        return None
    return value


def _optional_snowflake(name: str, errors: list[str]) -> int | None:
    """Return channel/guild ID if set, or None when the variable is omitted."""
    value = _get_raw(name)
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError:
        errors.append(f"{name} must be a numeric Discord ID (got: {value!r}).")
        return None
    if parsed <= 0:
        errors.append(f"{name} must be a positive integer (got: {parsed}).")
        return None
    return parsed


def _require_snowflake(name: str, errors: list[str]) -> int | None:
    value = _get_raw(name)
    if not value:
        errors.append(f"{name} is required but missing or empty.")
        return None
    try:
        parsed = int(value)
    except ValueError:
        errors.append(f"{name} must be a numeric Discord ID (got: {value!r}).")
        return None
    if parsed <= 0:
        errors.append(f"{name} must be a positive integer (got: {parsed}).")
        return None
    return parsed


def load_config() -> Config:
    """
    Load and validate all required settings from the environment.

    Raises:
        ConfigError: If any required variable is missing or invalid.
    """
    errors: list[str] = []

    token = _require_string("DISCORD_TOKEN", errors)
    guild_id = _require_snowflake("GUILD_ID", errors)
    verified_role_name = _require_string("VERIFIED_ROLE_NAME", errors)
    welcome_channel_id = _optional_snowflake("WELCOME_CHANNEL_ID", errors)
    log_channel_id = _require_snowflake("LOG_CHANNEL_ID", errors)
    member_channel_id = _optional_snowflake("MEMBER_CHANNEL_ID", errors)

    cooldown_raw = _get_raw("VERIFY_COOLDOWN_SECONDS")
    cooldown: int = 10
    if cooldown_raw:
        try:
            cooldown = int(cooldown_raw)
            if cooldown < 0:
                errors.append("VERIFY_COOLDOWN_SECONDS must be 0 or greater.")
        except ValueError:
            errors.append(
                f"VERIFY_COOLDOWN_SECONDS must be an integer (got: {cooldown_raw!r})."
            )

    timeout_raw = _get_raw("VERIFICATION_TIMEOUT_MINUTES")
    timeout_minutes: int = 30
    if timeout_raw:
        try:
            timeout_minutes = int(timeout_raw)
            if timeout_minutes < 0:
                errors.append("VERIFICATION_TIMEOUT_MINUTES must be 0 or greater.")
        except ValueError:
            errors.append(
                f"VERIFICATION_TIMEOUT_MINUTES must be an integer (got: {timeout_raw!r})."
            )

    if errors:
        raise ConfigError(errors)

    assert token is not None
    assert guild_id is not None
    assert verified_role_name is not None
    assert log_channel_id is not None

    # If WELCOME_CHANNEL_ID is omitted, use the log channel (backward compatible)
    if welcome_channel_id is None:
        welcome_channel_id = log_channel_id

    if welcome_channel_id == log_channel_id:
        logging.getLogger(__name__).warning(
            "WELCOME_CHANNEL_ID and LOG_CHANNEL_ID are the same (%s). "
            "Use separate channels: welcome for Verify button, logs for staff only.",
            log_channel_id,
        )

    database_path = _get_raw("DATABASE_PATH") or "data/verified_users.db"

    auto_raw = _get_raw("AUTO_SETUP_CHANNEL_PERMISSIONS").lower()
    auto_setup_channel_permissions = auto_raw not in ("0", "false", "no", "off")

    return Config(
        token=token,
        guild_id=guild_id,
        verified_role_name=verified_role_name,
        welcome_channel_id=welcome_channel_id,
        log_channel_id=log_channel_id,
        member_channel_id=member_channel_id,
        verify_cooldown_seconds=cooldown,
        verification_timeout_minutes=timeout_minutes,
        database_path=database_path,
        auto_setup_channel_permissions=auto_setup_channel_permissions,
    )
