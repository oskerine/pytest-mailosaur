"""Framework-independent Mailosaur REST client built on the standard library."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from .criteria import SearchCriteria, default_received_after, to_iso8601
from .errors import (
    MailosaurAPIError,
    MailosaurAuthenticationError,
    MailosaurConnectionError,
    MailosaurFeatureUnavailableError,
    MailosaurNotFoundError,
    MailosaurPermissionError,
    MailosaurRateLimitError,
    MailosaurTimeoutError,
)

__version__ = "0.2.0"

DEFAULT_BASE_URL = "https://mailosaur.com"
DEFAULT_TIMEOUT = 30.0
DEFAULT_POLL_DELAY_MS = 1000
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


@dataclass
class Response:
    """A decoded HTTP response. raw keeps the original bytes for binary downloads."""

    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None
    raw: bytes = b""


Transport = Callable[[str, str, Mapping[str, Any] | None, Any], Response]
"""(method, url, query, json_body) -> Response. Injectable for tests."""


def poll_delay_ms(header: str | None, poll_count: int) -> int:
    """Delay before the next poll, from Mailosaur's x-ms-delay header ("1000,1000,2000").

    Poll n uses the n-th entry; the last entry repeats. Invalid entries fall back to 1000 ms.
    """
    if not header:
        return DEFAULT_POLL_DELAY_MS
    entries = header.split(",")
    entry = entries[min(poll_count, len(entries) - 1)].strip()
    if not entry.isdigit():
        return DEFAULT_POLL_DELAY_MS
    return int(entry)


class _UrllibTransport:
    def __init__(self, api_key: str, request_timeout: float) -> None:
        token = base64.b64encode(f"{api_key}:".encode()).decode("ascii")
        self._auth = f"Basic {token}"
        self._timeout = request_timeout

    def __call__(
        self, method: str, url: str, query: Mapping[str, Any] | None, body: Any
    ) -> Response:
        if query:
            clean = {k: v for k, v in query.items() if v is not None and v != ""}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean)}"
        data = None
        headers = {
            "Authorization": self._auth,
            "Accept": "application/json",
            "User-Agent": f"pytest-mailosaur/{__version__}",
        }
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                raw = resp.read()
                return Response(resp.status, _lower_headers(resp.headers), _decode(raw), raw=raw)
        except urllib.error.HTTPError as err:
            raw = err.read() if hasattr(err, "read") else b""
            return Response(err.code, _lower_headers(err.headers), _decode(raw), raw=raw)
        except urllib.error.URLError as err:
            raise MailosaurConnectionError(
                f"Could not reach Mailosaur at {url}: {err.reason}"
            ) from err
        except TimeoutError as err:
            raise MailosaurConnectionError(f"Timed out contacting Mailosaur at {url}") from err


def _lower_headers(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def _decode(raw: bytes) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except ValueError:
        return text


def _enc(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _error_detail(body: Any) -> str:
    if isinstance(body, dict):
        for key in ("message", "title", "detail", "error"):
            value = body.get(key)
            if isinstance(value, str) and value:
                errors = body.get("errors")
                if isinstance(errors, list) and errors:
                    return f"{value}: {json.dumps(errors)[:300]}"
                return value
    if isinstance(body, str) and body.strip():
        return body.strip()[:300]
    return ""


class MailosaurClient:
    """Thin client for the Mailosaur REST API (https://mailosaur.com/docs/api/).

    Retries 429 and 5xx responses (honouring Retry-After) and turns error statuses into
    clear exception types.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int = 3,
        request_timeout: float = 30.0,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("api_key is required")
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self._transport: Transport = transport or _UrllibTransport(api_key, request_timeout)
        self._sleep = sleep

    # ---- low level -----------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        body: Any = None,
        feature: str | None = None,
    ) -> Response:
        url = self.base_url + path
        attempt = 0
        while True:
            resp = self._transport(method, url, query, body)
            if resp.status in RETRY_STATUSES and attempt < self.max_retries:
                self._sleep(self._retry_wait(resp, attempt))
                attempt += 1
                continue
            if 200 <= resp.status < 300:
                return resp
            raise self._error(resp, method, path, feature)

    @staticmethod
    def _retry_wait(resp: Response, attempt: int) -> float:
        retry_after = resp.headers.get("retry-after")
        if retry_after is not None and retry_after.strip() != "":
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                try:
                    when = parsedate_to_datetime(retry_after)
                    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError):
                    pass
        return float(min(2**attempt, 30))

    @staticmethod
    def _error(resp: Response, method: str, path: str, feature: str | None) -> MailosaurAPIError:
        detail = _error_detail(resp.body)
        suffix = f" Mailosaur said: {detail}" if detail else ""
        where = f"{method} {path}"
        kwargs: dict[str, Any] = {
            "status_code": resp.status,
            "method": method,
            "path": path,
            "body": resp.body,
        }
        if resp.status == 401:
            return MailosaurAuthenticationError(
                f"Mailosaur rejected the API key (401 on {where}). Check MAILOSAUR_API_KEY "
                f"(or --mailosaur-api-key); create a key in the Mailosaur dashboard under API keys."
                + suffix,
                **kwargs,
            )
        if resp.status == 403:
            if feature == "devices" or path.startswith("/api/devices"):
                return MailosaurFeatureUnavailableError(
                    f"Mailosaur refused access to the Authenticator (2FA) API (403 on {where}). "
                    "This feature is only included in some Mailosaur plans; "
                    "trial accounts do not include it. Use pytest_mailosaur.totp(secret) "
                    "to compute codes locally." + suffix,
                    **kwargs,
                )
            return MailosaurPermissionError(
                f"Mailosaur refused this request (403 on {where}). The API key may not have access "
                "to this inbox, or the feature is not included in your Mailosaur plan." + suffix,
                **kwargs,
            )
        if resp.status == 404:
            return MailosaurNotFoundError(
                f"Not found (404 on {where}). Check the message, device or inbox ID." + suffix,
                **kwargs,
            )
        if resp.status == 429:
            return MailosaurRateLimitError(
                f"Mailosaur rate limit exceeded (429 on {where}) after retries." + suffix, **kwargs
            )
        return MailosaurAPIError(
            f"Mailosaur request failed ({resp.status} on {where})." + suffix, **kwargs
        )

    # ---- servers / inboxes ---------------------------------------------------------

    def list_servers(self) -> list[dict[str, Any]]:
        return list(self.request("GET", "/api/servers").body.get("items", []))

    # ---- messages ------------------------------------------------------------------

    def list_messages(
        self,
        server_id: str,
        *,
        received_after: datetime | str | None = None,
        page: int | None = None,
        items_per_page: int | None = None,
        dir: str | None = None,
    ) -> list[dict[str, Any]]:
        query = {
            "server": server_id,
            "receivedAfter": _iso(received_after),
            "page": page,
            "itemsPerPage": items_per_page,
            "dir": dir,
        }
        return list(self.request("GET", "/api/messages", query=query).body.get("items", []))

    def search_page(
        self,
        server_id: str,
        criteria: SearchCriteria,
        *,
        received_after: datetime | str | None = None,
        page: int | None = 0,
        items_per_page: int | None = None,
        dir: str | None = None,
    ) -> Response:
        query = {
            "server": server_id,
            "receivedAfter": _iso(received_after),
            "page": page,
            "itemsPerPage": items_per_page,
            "dir": dir,
        }
        return self.request("POST", "/api/messages/search", query=query, body=criteria.to_payload())

    def search_messages(
        self,
        server_id: str,
        criteria: SearchCriteria,
        *,
        received_after: datetime | str | None = None,
        items_per_page: int | None = None,
        dir: str | None = None,
    ) -> list[dict[str, Any]]:
        resp = self.search_page(
            server_id,
            criteria,
            received_after=received_after,
            items_per_page=items_per_page,
            dir=dir,
        )
        return list(resp.body.get("items", []))

    def get_message(self, message_id: str) -> dict[str, Any]:
        body = self.request("GET", f"/api/messages/{_enc(message_id)}").body
        return dict(body)

    def delete_message(self, message_id: str, *, missing_ok: bool = True) -> bool:
        """Delete a message. Returns False if it was already gone (when missing_ok)."""
        try:
            self.request("DELETE", f"/api/messages/{_enc(message_id)}")
        except MailosaurNotFoundError:
            if missing_ok:
                return False
            raise
        return True

    def delete_all_messages(self, server_id: str) -> None:
        self.request("DELETE", "/api/messages", query={"server": server_id})

    def download_attachment(self, attachment_id: str) -> bytes:
        """Download the raw content of an attachment by id.

        Mailosaur serves attachments from GET /api/files/attachments/{id}.
        The request still retries 429/5xx like the JSON endpoints.
        """
        resp = self.request("GET", f"/api/files/attachments/{_enc(attachment_id)}")
        if resp.raw:
            return resp.raw
        if isinstance(resp.body, bytes):
            return resp.body
        if isinstance(resp.body, str):
            return resp.body.encode("utf-8")
        return b""

    def create_message(
        self,
        server_id: str,
        *,
        to: str,
        subject: str | None = None,
        text: str | None = None,
        html: str | None = None,
        send: bool = False,
        cc: str | None = None,
        send_from: str | None = None,
    ) -> dict[str, Any]:
        """Create a message in the inbox (POST /api/messages?server=...).

        With send=False (default) Mailosaur stores the message in the inbox without sending it,
        which is handy for testing the tests themselves. With send=True the recipient must be a
        verified address.
        """
        payload: dict[str, Any] = {"to": to, "send": send}
        for key, value in (
            ("subject", subject),
            ("text", text),
            ("html", html),
            ("cc", cc),
            ("from", send_from),
        ):
            if value is not None:
                payload[key] = value
        return dict(
            self.request("POST", "/api/messages", query={"server": server_id}, body=payload).body
        )

    def wait_for_message(
        self,
        server_id: str,
        criteria: SearchCriteria,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        received_after: datetime | str | None = None,
        dir: str | None = None,
    ) -> dict[str, Any]:
        """Poll search until a matching message exists, then return the full newest match.

        timeout is in seconds. received_after defaults to one hour ago.
        """
        if criteria.is_empty():
            raise ValueError(
                "Set at least one search criterion (sent_to, sent_from, subject or body)"
            )
        if received_after is None:
            received_after = default_received_after()
        start = time.monotonic()
        polls = 0
        while True:
            resp = self.search_page(
                server_id,
                criteria,
                received_after=received_after,
                page=0,
                items_per_page=1,
                dir=dir,
            )
            items = resp.body.get("items", []) if isinstance(resp.body, dict) else []
            if items:
                return self.get_message(str(items[0]["id"]))
            delay = poll_delay_ms(resp.headers.get("x-ms-delay"), polls) / 1000.0
            polls += 1
            elapsed = time.monotonic() - start
            if elapsed + delay > timeout:
                remaining = timeout - elapsed
                if remaining > 0:
                    self._sleep(remaining)
                    # one last look right at the deadline
                    resp = self.search_page(
                        server_id,
                        criteria,
                        received_after=received_after,
                        page=0,
                        items_per_page=1,
                        dir=dir,
                    )
                    items = resp.body.get("items", []) if isinstance(resp.body, dict) else []
                    if items:
                        return self.get_message(str(items[0]["id"]))
                raise MailosaurTimeoutError(
                    f"No matching message arrived in inbox {server_id} within {timeout:g} s. "
                    f"Criteria: {criteria.describe()}; received after {_iso(received_after)}. "
                    "By default only messages received in the last hour are checked "
                    "(pass received_after to change this)."
                )
            self._sleep(delay)

    # ---- devices (Authenticator / TOTP) --------------------------------------------

    def list_devices(self) -> list[dict[str, Any]]:
        return list(self.request("GET", "/api/devices", feature="devices").body.get("items", []))

    def get_device_otp(self, device_id: str) -> dict[str, Any]:
        return dict(
            self.request("GET", f"/api/devices/{_enc(device_id)}/otp", feature="devices").body
        )

    def otp_from_secret(self, shared_secret: str) -> dict[str, Any]:
        return dict(
            self.request(
                "POST", "/api/devices/otp", body={"sharedSecret": shared_secret}, feature="devices"
            ).body
        )


def _iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return to_iso8601(value)


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_TIMEOUT",
    "MailosaurClient",
    "Response",
    "Transport",
    "poll_delay_ms",
]
