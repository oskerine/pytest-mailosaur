"""pytest plugin: options and fixtures for Mailosaur."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from .core.client import MailosaurClient
from .core.config import MailosaurSettings, resolve_settings
from .core.inbox import MailosaurInbox

_INI = {
    "mailosaur_api_key": "Mailosaur API key (prefer the MAILOSAUR_API_KEY environment variable)",
    "mailosaur_server_id": "Mailosaur inbox (server) ID",
    "mailosaur_timeout": "Seconds to wait for a message (default 30)",
    "mailosaur_cleanup": "Delete messages of each test afterwards: true/false (default true)",
    "mailosaur_base_url": "Mailosaur API base URL (default https://mailosaur.com)",
}


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("mailosaur", "Mailosaur email and SMS testing")
    group.addoption(
        "--mailosaur-api-key", dest="mailosaur_api_key", default=None, help="Mailosaur API key"
    )
    group.addoption(
        "--mailosaur-server-id",
        dest="mailosaur_server_id",
        default=None,
        help="Mailosaur inbox (server) ID",
    )
    group.addoption(
        "--mailosaur-timeout",
        dest="mailosaur_timeout",
        default=None,
        help="Seconds to wait for a message (default 30)",
    )
    group.addoption(
        "--mailosaur-cleanup",
        dest="mailosaur_cleanup",
        default=None,
        choices=["true", "false"],
        help="Delete messages sent to addresses created by each test (default true)",
    )
    group.addoption(
        "--mailosaur-base-url",
        dest="mailosaur_base_url",
        default=None,
        help="Mailosaur API base URL",
    )
    for name, help_text in _INI.items():
        parser.addini(name, help_text, default=None)


def _option(config: pytest.Config, name: str) -> Any:
    return getattr(config.option, name, None)


def _ini(config: pytest.Config, name: str) -> Any:
    try:
        return config.getini(name)
    except ValueError:
        return None


@pytest.fixture(scope="session")
def mailosaur_settings(pytestconfig: pytest.Config) -> MailosaurSettings:
    """Resolved Mailosaur settings (CLI > ini > environment)."""
    keys = ("api_key", "server_id", "timeout", "cleanup", "base_url")
    cli = {k: _option(pytestconfig, f"mailosaur_{k}") for k in keys}
    ini = {k: _ini(pytestconfig, f"mailosaur_{k}") for k in keys}
    return resolve_settings(cli=cli, ini=ini)


@pytest.fixture(scope="session")
def mailosaur_client(mailosaur_settings: MailosaurSettings) -> MailosaurClient:
    """Session-scoped Mailosaur API client."""
    return MailosaurClient(
        mailosaur_settings.require_api_key(), base_url=mailosaur_settings.base_url
    )


@pytest.fixture
def mailosaur_inbox(
    mailosaur_client: MailosaurClient, mailosaur_settings: MailosaurSettings
) -> Iterator[MailosaurInbox]:
    """Inbox helper for one test. Cleans up its messages afterwards when cleanup is enabled."""
    inbox = MailosaurInbox(
        mailosaur_client,
        mailosaur_settings.require_server_id(),
        timeout=mailosaur_settings.timeout,
        cleanup=mailosaur_settings.cleanup,
    )
    yield inbox
    if inbox.cleanup_enabled:
        inbox.cleanup()


@pytest.fixture
def mailosaur_email(mailosaur_inbox: MailosaurInbox, request: pytest.FixtureRequest) -> str:
    """A unique email address for this test: test-<test name>-<random>@<inbox>.mailosaur.net."""
    slug = request.node.name.split("[", 1)[0]
    if slug.startswith("test_"):
        slug = slug[5:]
    return mailosaur_inbox.generate_email(slug)
