"""MailosaurInbox: per-test helper around one Mailosaur inbox (server)."""

from __future__ import annotations

import os
import re
import secrets
import warnings
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from .client import DEFAULT_TIMEOUT, MailosaurClient
from .criteria import MatchMode, SearchCriteria, build_criteria
from .errors import MailosaurConfigError, MailosaurError
from .message import MailosaurMessage
from .totp import Totp, totp

SERVER_ID_RE = re.compile(r"^[a-z0-9]{8}$")


def normalize_server_id(value: str) -> str:
    """Accept an inbox ID, or a full address / domain like abc12345.mailosaur.net."""
    text = value.strip().lower()
    if "@" in text:
        text = text.split("@", 1)[1]
    text = text.split(".", 1)[0]
    return text


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:40] or "test"


class MailosaurInbox:
    """High-level access to one inbox.

    Tracks the addresses it generated and the messages it created or returned, so
    cleanup() can remove only what belongs to the current test.
    """

    def __init__(
        self,
        client: MailosaurClient,
        server_id: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        cleanup: bool = True,
    ) -> None:
        server_id = normalize_server_id(server_id)
        if not SERVER_ID_RE.match(server_id):
            raise MailosaurConfigError(
                f"Invalid Mailosaur inbox ID {server_id!r}: expected 8 letters or digits, "
                "e.g. abc12345 (the first part of <inbox>.mailosaur.net)"
            )
        self.client = client
        self.server_id = server_id
        self.timeout = timeout
        self.cleanup_enabled = cleanup
        self.addresses: list[str] = []
        self.message_ids: list[str] = []

    # ---- addresses -----------------------------------------------------------------

    @property
    def domain(self) -> str:
        return f"{self.server_id}.mailosaur.net"

    def generate_email(self, slug: str = "test") -> str:
        """A unique address test-<slug>-<random>@<inbox>.mailosaur.net, tracked for cleanup.

        Under pytest-xdist the local part is prefixed with the worker name
        (for example ``test-gw0-signup-...``) so logs from parallel workers
        are easy to tell apart. Random suffixes keep addresses unique.
        """
        worker = os.environ.get("PYTEST_XDIST_WORKER", "").strip()
        if worker:
            slug = f"{worker}-{slug}"
        address = f"test-{slugify(slug)}-{secrets.token_hex(4)}@{self.domain}"
        self.track_address(address)
        return address

    def address(self, local_part: str) -> str:
        """Any address at this inbox's domain, e.g. address('billing')."""
        local = local_part.split("@", 1)[0]
        address = f"{local}@{self.domain}"
        self.track_address(address)
        return address

    def track_address(self, address: str) -> None:
        if address.lower() not in (a.lower() for a in self.addresses):
            self.addresses.append(address)

    def track_message(self, message: MailosaurMessage | str) -> None:
        message_id = message if isinstance(message, str) else message.id
        if message_id and message_id not in self.message_ids:
            self.message_ids.append(message_id)

    # ---- reading -------------------------------------------------------------------

    def _wrap(self, data: Mapping[str, Any]) -> MailosaurMessage:
        message = MailosaurMessage(data, self.client)
        self.track_message(message)
        return message

    def wait_for_email(
        self,
        sent_to: str | None = None,
        subject_contains: str | None = None,
        *,
        sent_from: str | None = None,
        body_contains: str | None = None,
        received_after: datetime | str | None = None,
        timeout: float | None = None,
        match: MatchMode = "ALL",
        criteria: SearchCriteria | Mapping[str, Any] | None = None,
    ) -> MailosaurMessage:
        """Wait until an email matching the criteria arrives and return it (newest match)."""
        return self.wait_for_message(
            criteria,
            sent_to=sent_to,
            sent_from=sent_from,
            subject_contains=subject_contains,
            body_contains=body_contains,
            received_after=received_after,
            timeout=timeout,
            match=match,
        )

    def wait_for_sms(self, sent_to: str, **kwargs: Any) -> MailosaurMessage:
        """Wait for an SMS sent to a Mailosaur phone number."""
        return self.wait_for_message(sent_to=sent_to, **kwargs)

    def wait_for_message(
        self,
        criteria: SearchCriteria | Mapping[str, Any] | None = None,
        *,
        sent_to: str | None = None,
        sent_from: str | None = None,
        subject: str | None = None,
        subject_contains: str | None = None,
        body: str | None = None,
        body_contains: str | None = None,
        received_after: datetime | str | None = None,
        timeout: float | None = None,
        match: MatchMode | None = None,
    ) -> MailosaurMessage:
        built = build_criteria(
            criteria,
            sent_to=sent_to,
            sent_from=sent_from,
            subject=subject,
            subject_contains=subject_contains,
            body=body,
            body_contains=body_contains,
            match=match,
        )
        if built.is_empty():
            raise MailosaurConfigError(
                "wait_for_message needs at least one criterion: sent_to, sent_from, "
                "subject_contains or body_contains"
            )
        if built.sent_to:
            self.track_address(built.sent_to)
        data = self.client.wait_for_message(
            self.server_id,
            built,
            timeout=self.timeout if timeout is None else timeout,
            received_after=received_after,
        )
        return self._wrap(data)

    def get_message(self, message_id: str) -> MailosaurMessage:
        return self._wrap(self.client.get_message(message_id))

    def search(
        self,
        criteria: SearchCriteria | Mapping[str, Any] | None = None,
        *,
        received_after: datetime | str | None = None,
        **kwargs: Any,
    ) -> list[MailosaurMessage]:
        """Search without waiting. Returns full messages, newest first."""
        built = build_criteria(criteria, **kwargs)
        if built.is_empty():
            raise MailosaurConfigError("search needs at least one criterion")
        summaries = self.client.search_messages(
            self.server_id, built, received_after=received_after
        )
        return [self._wrap(self.client.get_message(str(s["id"]))) for s in summaries]

    def list_messages(
        self,
        *,
        received_after: datetime | str | None = None,
        items_per_page: int | None = None,
    ) -> list[dict[str, Any]]:
        """Message summaries in the inbox, newest first."""
        return self.client.list_messages(
            self.server_id, received_after=received_after, items_per_page=items_per_page
        )

    # ---- writing -------------------------------------------------------------------

    def create_message(
        self,
        to: str,
        *,
        subject: str | None = None,
        text: str | None = None,
        html: str | None = None,
        send: bool = False,
    ) -> MailosaurMessage:
        """Create a test message in the inbox (not sent anywhere unless send=True)."""
        data = self.client.create_message(
            self.server_id, to=to, subject=subject, text=text, html=html, send=send
        )
        self.track_address(to)
        return self._wrap(data)

    def delete_message(self, message: MailosaurMessage | str) -> None:
        message_id = message if isinstance(message, str) else message.id
        self.client.delete_message(message_id)
        if message_id in self.message_ids:
            self.message_ids.remove(message_id)

    def delete_all(self) -> None:
        """Delete every message in the inbox. Use with care on shared inboxes."""
        self.client.delete_all_messages(self.server_id)
        self.message_ids.clear()

    # ---- devices -------------------------------------------------------------------

    def get_totp(self, device_id: str) -> str:
        """Current one-time password of a saved Mailosaur Authenticator device."""
        return str(self.client.get_device_otp(device_id).get("code", ""))

    def totp_from_secret(self, shared_secret: str, *, local: bool = False) -> str:
        """Current TOTP for a base32 secret. local=True computes it without calling Mailosaur."""
        if local:
            return totp(shared_secret).code
        return str(self.client.otp_from_secret(shared_secret).get("code", ""))

    @staticmethod
    def local_totp(shared_secret: str) -> Totp:
        return totp(shared_secret)

    # ---- cleanup -------------------------------------------------------------------

    def cleanup(self) -> list[str]:
        """Delete messages tracked for this test and messages sent to tracked addresses.

        Returns the IDs deleted. Errors are reported as warnings so teardown never hides
        the test result.
        """
        deleted: list[str] = []
        candidates: list[str] = list(self.message_ids)
        for address in self.addresses:
            try:
                found = self.client.search_messages(
                    self.server_id, SearchCriteria(sent_to=address), items_per_page=1000
                )
            except MailosaurError as err:
                warnings.warn(
                    f"pytest-mailosaur cleanup: could not search messages for {address}: {err}",
                    stacklevel=2,
                )
                continue
            candidates.extend(str(item["id"]) for item in found if item.get("id"))
        for message_id in dict.fromkeys(candidates):
            try:
                self.client.delete_message(message_id)
                deleted.append(message_id)
            except MailosaurError as err:
                warnings.warn(
                    f"pytest-mailosaur cleanup: could not delete message {message_id}: {err}",
                    stacklevel=2,
                )
        self.message_ids.clear()
        self.addresses.clear()
        return deleted
