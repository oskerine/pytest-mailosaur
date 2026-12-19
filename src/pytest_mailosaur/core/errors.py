"""Exception types raised by pytest-mailosaur."""

from __future__ import annotations

from typing import Any


class MailosaurError(Exception):
    """Base class for all errors raised by pytest-mailosaur."""


class MailosaurConfigError(MailosaurError):
    """The plugin is not configured (missing API key or inbox ID, invalid option value)."""


class MailosaurAPIError(MailosaurError):
    """Mailosaur answered with an error status."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        method: str | None = None,
        path: str | None = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.method = method
        self.path = path
        self.body = body


class MailosaurAuthenticationError(MailosaurAPIError):
    """HTTP 401: the API key is missing, wrong or revoked."""


class MailosaurPermissionError(MailosaurAPIError):
    """HTTP 403: the API key may not use this inbox or feature."""


class MailosaurFeatureUnavailableError(MailosaurPermissionError):
    """HTTP 403 from a feature only included in some Mailosaur plans (Authenticator devices)."""


class MailosaurNotFoundError(MailosaurAPIError):
    """HTTP 404: the message, device or inbox does not exist."""


class MailosaurRateLimitError(MailosaurAPIError):
    """HTTP 429: too many requests, even after retries."""


class MailosaurTimeoutError(MailosaurError, TimeoutError):
    """No message matching the criteria arrived before the timeout."""


class MailosaurExtractionError(MailosaurError, AssertionError):
    """A code or link was requested but none was found in the message."""


class MailosaurConnectionError(MailosaurError):
    """The Mailosaur API could not be reached."""
