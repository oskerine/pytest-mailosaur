"""MailosaurMessage: a received email or SMS with code and link helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .criteria import parse_datetime
from .errors import MailosaurExtractionError
from .extract import (
    Link,
    extract_codes,
    extract_link_objects,
    html_to_text,
    plain_text,
)

if TYPE_CHECKING:
    from .client import MailosaurClient


class Address:
    """A sender or recipient."""

    __slots__ = ("email", "name", "phone")

    def __init__(self, data: Mapping[str, Any]) -> None:
        self.name: str = str(data.get("name") or "")
        self.email: str | None = data.get("email") or None
        self.phone: str | None = data.get("phone") or None

    def __str__(self) -> str:
        return self.email or self.phone or self.name

    def __repr__(self) -> str:
        return f"Address({str(self)!r})"


class MailosaurMessage:
    """A full Mailosaur message. The original JSON is available as .raw."""

    def __init__(self, data: Mapping[str, Any], client: MailosaurClient | None = None) -> None:
        self.raw: dict[str, Any] = dict(data)
        self._client = client

    # ---- basic fields --------------------------------------------------------------

    @property
    def id(self) -> str:
        return str(self.raw.get("id", ""))

    @property
    def type(self) -> str:
        return str(self.raw.get("type", ""))

    @property
    def subject(self) -> str:
        return str(self.raw.get("subject") or "")

    @property
    def received(self) -> datetime | None:
        return parse_datetime(self.raw.get("received"))

    @property
    def sender(self) -> list[Address]:
        return [Address(a) for a in self.raw.get("from") or [] if isinstance(a, Mapping)]

    @property
    def to(self) -> list[Address]:
        return [Address(a) for a in self.raw.get("to") or [] if isinstance(a, Mapping)]

    @property
    def recipients(self) -> list[str]:
        return [str(a) for a in self.to]

    def _part(self, name: str, key: str) -> str:
        part = self.raw.get(name) or {}
        if isinstance(part, Mapping) and part.get(key):
            return str(part[key])
        return ""

    @property
    def text(self) -> str:
        """Plain-text body."""
        return self._part("text", "body")

    @property
    def html(self) -> str:
        """HTML body."""
        return self._part("html", "body")

    @property
    def body(self) -> str:
        """Text body, or the HTML body converted to text."""
        return plain_text(self.raw) or html_to_text(self.html)

    @property
    def attachments(self) -> list[dict[str, Any]]:
        return [dict(a) for a in self.raw.get("attachments") or [] if isinstance(a, Mapping)]

    def download_attachment(self, attachment_id: str) -> bytes:
        """Download the raw bytes of one of this message's attachments.

        Attachment metadata (id, fileName, contentType, length) is in
        ``message.attachments``. Raises RuntimeError if the message has no
        attached client.
        """
        if self._client is None:
            raise RuntimeError("This message is not attached to a client")
        return self._client.download_attachment(attachment_id)

    # ---- codes ---------------------------------------------------------------------

    def extract_codes(
        self,
        pattern: str | re.Pattern[str] | None = None,
        *,
        extractors: Sequence[str] | None = None,
    ) -> list[str]:
        """All verification codes found, best first. Empty list if none."""
        return extract_codes(self.raw, pattern=pattern, extractors=extractors)

    def extract_code(
        self,
        pattern: str | re.Pattern[str] | None = None,
        *,
        extractors: Sequence[str] | None = None,
    ) -> str:
        """The first verification code; raises MailosaurExtractionError if there is none."""
        codes = self.extract_codes(pattern, extractors=extractors)
        if not codes:
            how = (
                f"pattern {pattern!r}"
                if pattern is not None
                else "Mailosaur detection or 4-8 digits"
            )
            raise MailosaurExtractionError(
                f"No verification code found in message {self.id} ({self.subject!r}) using {how}. "
                f"Body starts: {self.body[:200]!r}"
            )
        return codes[0]

    @property
    def code(self) -> str | None:
        """The first verification code, or None."""
        codes = self.extract_codes()
        return codes[0] if codes else None

    # ---- links ---------------------------------------------------------------------

    def extract_link_objects(
        self,
        contains: str | None = None,
        pattern: str | re.Pattern[str] | None = None,
        *,
        domain: str | None = None,
        text_contains: str | None = None,
    ) -> list[Link]:
        return extract_link_objects(
            self.raw,
            contains=contains,
            pattern=pattern,
            domain=domain,
            text_contains=text_contains,
        )

    def extract_links(
        self,
        contains: str | None = None,
        pattern: str | re.Pattern[str] | None = None,
        *,
        domain: str | None = None,
        text_contains: str | None = None,
    ) -> list[str]:
        """All link URLs, optionally filtered by substring, regex, domain or link text."""
        return _unique(
            link.href
            for link in self.extract_link_objects(
                contains, pattern, domain=domain, text_contains=text_contains
            )
        )

    def extract_link(
        self,
        contains: str | None = None,
        pattern: str | re.Pattern[str] | None = None,
        *,
        domain: str | None = None,
        text_contains: str | None = None,
    ) -> str:
        """The first matching link URL. Raises MailosaurExtractionError if none matches."""
        links = self.extract_links(contains, pattern, domain=domain, text_contains=text_contains)
        if not links:
            filters = {
                k: v
                for k, v in (
                    ("contains", contains),
                    ("pattern", pattern),
                    ("domain", domain),
                    ("text_contains", text_contains),
                )
                if v is not None
            }
            available = self.extract_links()
            raise MailosaurExtractionError(
                f"No link found in message {self.id} ({self.subject!r})"
                + (f" matching {filters}" if filters else "")
                + f". Links in the message: {available or 'none'}"
            )
        return links[0]

    @property
    def links(self) -> list[str]:
        return self.extract_links()

    # ---- actions -------------------------------------------------------------------

    def delete(self) -> None:
        """Delete this message from the inbox."""
        if self._client is None:
            raise RuntimeError("This message is not attached to a client")
        self._client.delete_message(self.id)

    def refresh(self) -> MailosaurMessage:
        if self._client is None:
            raise RuntimeError("This message is not attached to a client")
        return MailosaurMessage(self._client.get_message(self.id), self._client)

    def __repr__(self) -> str:
        return f"MailosaurMessage(id={self.id!r}, type={self.type!r}, subject={self.subject!r})"


def _unique(values: Any) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out
