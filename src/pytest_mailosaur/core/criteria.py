"""Search criteria and small matching helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from .errors import MailosaurConfigError

MatchMode = Literal["ALL", "ANY"]

DEFAULT_LOOKBACK = timedelta(hours=1)


@dataclass(frozen=True)
class SearchCriteria:
    """Criteria for finding messages, as understood by Mailosaur's search API.

    - sent_to: full email address or phone number the message was sent to
    - sent_from: full email address or phone number the message was sent from
    - subject: text to find in the subject line
    - body: text to find in the body
    - match: "ALL" (default) requires every given criterion, "ANY" requires one
    """

    sent_to: str | None = None
    sent_from: str | None = None
    subject: str | None = None
    body: str | None = None
    match: MatchMode = "ALL"

    def to_payload(self) -> dict[str, str]:
        payload: dict[str, str] = {}
        if self.sent_to:
            payload["sentTo"] = self.sent_to
        if self.sent_from:
            payload["sentFrom"] = self.sent_from
        if self.subject:
            payload["subject"] = self.subject
        if self.body:
            payload["body"] = self.body
        if payload and self.match != "ALL":
            payload["match"] = self.match
        return payload

    def is_empty(self) -> bool:
        return not any((self.sent_to, self.sent_from, self.subject, self.body))

    def describe(self) -> str:
        parts = [f"{k}={v!r}" for k, v in self.to_payload().items()]
        return ", ".join(parts) if parts else "(no criteria)"


def build_criteria(
    criteria: SearchCriteria | Mapping[str, Any] | None = None,
    *,
    sent_to: str | None = None,
    sent_from: str | None = None,
    subject: str | None = None,
    subject_contains: str | None = None,
    body: str | None = None,
    body_contains: str | None = None,
    match: MatchMode | None = None,
) -> SearchCriteria:
    """Build SearchCriteria from a SearchCriteria, a mapping, and/or keyword arguments.

    subject_contains / body_contains are aliases of subject / body.
    """
    if subject and subject_contains:
        raise MailosaurConfigError("Pass either subject or subject_contains, not both")
    if body and body_contains:
        raise MailosaurConfigError("Pass either body or body_contains, not both")

    base = SearchCriteria()
    if isinstance(criteria, SearchCriteria):
        base = criteria
    elif isinstance(criteria, Mapping):
        unknown = set(criteria) - {
            "sent_to",
            "sent_from",
            "subject",
            "subject_contains",
            "body",
            "body_contains",
            "match",
        }
        if unknown:
            raise MailosaurConfigError(f"Unknown search criteria: {', '.join(sorted(unknown))}")
        base = build_criteria(**dict(criteria))
    elif criteria is not None:
        raise MailosaurConfigError("criteria must be SearchCriteria or a mapping")

    mode = match or base.match
    if mode not in ("ALL", "ANY"):
        raise MailosaurConfigError('match must be "ALL" or "ANY"')
    return SearchCriteria(
        sent_to=sent_to or base.sent_to,
        sent_from=sent_from or base.sent_from,
        subject=subject or subject_contains or base.subject,
        body=body or body_contains or base.body,
        match=mode,
    )


def to_iso8601(value: datetime) -> str:
    """UTC ISO-8601 with millisecond precision, as Mailosaur expects."""
    if value.tzinfo is None:
        value = value.astimezone()
    value = value.astimezone(timezone.utc)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_datetime(value: str | None) -> datetime | None:
    """Parse a Mailosaur timestamp such as 2026-12-19T14:30:50.6781981Z."""
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    # Python < 3.11 accepts at most 6 fractional digits.
    m = re.match(r"^(.*\.\d{6})\d+(.*)$", text)
    if m:
        text = m.group(1) + m.group(2)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def default_received_after(now: datetime | None = None) -> datetime:
    """Like the official clients: only messages from the last hour are considered by default."""
    return (now or datetime.now(timezone.utc)) - DEFAULT_LOOKBACK


def link_domain(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
