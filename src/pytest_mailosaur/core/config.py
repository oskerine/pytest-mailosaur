"""Resolving plugin settings from CLI options, ini options and environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .client import DEFAULT_BASE_URL, DEFAULT_TIMEOUT
from .errors import MailosaurConfigError
from .inbox import normalize_server_id

_TRUE = {"1", "true", "yes", "on", "y"}
_FALSE = {"0", "false", "no", "off", "n"}


def parse_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise MailosaurConfigError(f"{name} must be true or false, got {value!r}")


def parse_timeout(value: Any, name: str) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise MailosaurConfigError(f"{name} must be a number of seconds, got {value!r}") from None
    if seconds < 0:
        raise MailosaurConfigError(f"{name} must not be negative, got {value!r}")
    return seconds


@dataclass(frozen=True)
class MailosaurSettings:
    api_key: str | None
    server_id: str | None
    timeout: float = DEFAULT_TIMEOUT
    cleanup: bool = True
    base_url: str = DEFAULT_BASE_URL

    def require_api_key(self) -> str:
        if not self.api_key:
            raise MailosaurConfigError(
                "Mailosaur API key is not configured. Set MAILOSAUR_API_KEY, "
                "set mailosaur_api_key in pytest config, or pass --mailosaur-api-key."
            )
        return self.api_key

    def require_server_id(self) -> str:
        if not self.server_id:
            raise MailosaurConfigError(
                "Mailosaur inbox ID is not configured. Set MAILOSAUR_SERVER_ID (or "
                "MAILOSAUR_INBOX_ID), add 'mailosaur_server_id = ...' to your pytest "
                "configuration, or pass --mailosaur-server-id."
            )
        return self.server_id


def _first(*values: Any) -> Any:
    for v in values:
        if v is not None and v != "":
            return v
    return None


def resolve_settings(
    *,
    cli: Mapping[str, Any] | None = None,
    ini: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> MailosaurSettings:
    """Priority: command line > ini file > environment variables > defaults."""
    cli = cli or {}
    ini = ini or {}
    env = os.environ if env is None else env

    api_key = _first(cli.get("api_key"), ini.get("api_key"), env.get("MAILOSAUR_API_KEY"))
    server = _first(
        cli.get("server_id"),
        ini.get("server_id"),
        env.get("MAILOSAUR_SERVER_ID"),
        env.get("MAILOSAUR_INBOX_ID"),
    )
    timeout = _first(cli.get("timeout"), ini.get("timeout"), env.get("MAILOSAUR_TIMEOUT"))
    cleanup = _first(cli.get("cleanup"), ini.get("cleanup"), env.get("MAILOSAUR_CLEANUP"))
    base_url = _first(cli.get("base_url"), ini.get("base_url"), env.get("MAILOSAUR_BASE_URL"))

    return MailosaurSettings(
        api_key=str(api_key) if api_key is not None else None,
        server_id=normalize_server_id(str(server)) if server is not None else None,
        timeout=DEFAULT_TIMEOUT if timeout is None else parse_timeout(timeout, "mailosaur timeout"),
        cleanup=True if cleanup is None else parse_bool(cleanup, "mailosaur cleanup"),
        base_url=str(base_url) if base_url is not None else DEFAULT_BASE_URL,
    )
