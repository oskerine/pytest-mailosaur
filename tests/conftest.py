"""Shared fixtures: an in-process fake of the Mailosaur REST API."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

pytest_plugins = ["pytester"]

API_KEY = "test-api-key"
SERVER_ID = "abcd1234"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def make_message(
    to: str,
    *,
    subject: str = "Hello",
    text: str | None = None,
    html: str | None = None,
    codes: list[str] | None = None,
    links: list[tuple[str, str]] | None = None,
    sender: str = "noreply@example.com",
    visible_at: float | None = None,
    message_id: str | None = None,
) -> dict[str, Any]:
    code_list = [{"value": c} for c in codes or []]
    link_list = [{"href": h, "text": t} for h, t in links or []]
    return {
        "id": message_id or str(uuid.uuid4()),
        "server": SERVER_ID,
        "type": "Email",
        "subject": subject,
        "from": [{"name": "", "email": sender}],
        "to": [{"name": "", "email": to}],
        "cc": [],
        "bcc": [],
        "received": now_iso(),
        "html": {"body": html or "", "codes": code_list, "links": link_list},
        "text": {"body": text or "", "codes": code_list, "links": []},
        "attachments": [],
        "_visible_at": visible_at if visible_at is not None else 0.0,
    }


@dataclass
class FakeMailosaur:
    url: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    requests: list[tuple[str, str, dict[str, list[str]]]] = field(default_factory=list)
    forced: list[tuple[int, dict[str, str]]] = field(default_factory=list)
    delay_header: str | None = "50,50,100"
    devices_allowed: bool = False
    files: dict[str, bytes] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, message: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.messages.append(message)
        return message

    def deliver_later(self, message: dict[str, Any], delay: float) -> dict[str, Any]:
        message["_visible_at"] = time.monotonic() + delay
        return self.add(message)

    def visible(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self.lock:
            return [m for m in self.messages if m["_visible_at"] <= now]

    def ids(self) -> set[str]:
        with self.lock:
            return {m["id"] for m in self.messages}

    def count_requests(self, method: str, path_prefix: str) -> int:
        return sum(1 for m, p, _ in self.requests if m == method and p.startswith(path_prefix))


def _summary(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if k not in ("html", "text", "attachments", "_visible_at")}


def _public(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if k != "_visible_at"}


class _Handler(BaseHTTPRequestHandler):
    server: Any

    def log_message(self, format: str, *args: Any) -> None:
        pass

    @property
    def fake(self) -> FakeMailosaur:
        return self.server.fake  # type: ignore[no-any-return]

    def _send(self, status: int, body: Any = None, headers: dict[str, str] | None = None) -> None:
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if data:
            self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return None
        return json.loads(self.rfile.read(length))

    def _authorized(self) -> bool:
        auth = self.headers.get("Authorization", "")
        expected = "Basic " + base64.b64encode(f"{API_KEY}:".encode()).decode()
        return auth == expected

    def _handle(self, method: str) -> None:
        parts = urlsplit(self.path)
        path = parts.path
        query = parse_qs(parts.query)
        fake = self.fake
        fake.requests.append((method, path, query))
        if not self._authorized():
            self._send(401, {"message": "Authentication failed"})
            return
        if fake.forced:
            status, headers = fake.forced.pop(0)
            self._send(status, {"message": "forced"}, headers)
            return
        body = self._body() if method in ("POST", "PUT") else None

        if path == "/api/servers" and method == "GET":
            self._send(200, {"items": [{"id": SERVER_ID, "name": "Test inbox"}]})
            return
        if path == "/api/messages/search" and method == "POST":
            items = [m for m in fake.visible() if _matches(m, body or {})]
            items.sort(key=lambda m: m["received"], reverse=True)
            headers = {"x-ms-delay": fake.delay_header} if fake.delay_header else {}
            self._send(200, {"items": [_summary(m) for m in items]}, headers)
            return
        if path == "/api/messages" and method == "GET":
            items = sorted(fake.visible(), key=lambda m: m["received"], reverse=True)
            self._send(200, {"items": [_summary(m) for m in items]})
            return
        if path == "/api/messages" and method == "POST":
            payload = body or {}
            html = payload.get("html") or ""
            text = payload.get("text") or ""
            codes = re.findall(r"(?<!\d)\d{4,8}(?!\d)", text or html)
            links = re.findall(r'href="([^"]+)"[^>]*>([^<]*)<', html)
            msg = make_message(
                payload["to"],
                subject=payload.get("subject") or "",
                text=text,
                html=html,
                codes=list(dict.fromkeys(codes)),
                links=links,
            )
            fake.add(msg)
            self._send(200, _public(msg))
            return
        if path == "/api/messages" and method == "DELETE":
            with fake.lock:
                fake.messages.clear()
            self._send(204)
            return
        m = re.fullmatch(r"/api/files/attachments/([^/]+)", path)
        if m and method == "GET":
            content = fake.files.get(m.group(1))
            if content is None:
                self._send(404, {"title": "Not Found", "status": 404})
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        m = re.fullmatch(r"/api/messages/([^/]+)", path)
        if m:
            message_id = m.group(1)
            found = next((x for x in fake.visible() if x["id"] == message_id), None)
            if found is None:
                self._send(404, {"title": "Not Found", "status": 404})
                return
            if method == "GET":
                self._send(200, _public(found))
                return
            if method == "DELETE":
                with fake.lock:
                    fake.messages.remove(found)
                self._send(204)
                return
        if path.startswith("/api/devices"):
            if not fake.devices_allowed:
                self._send(403, {"message": "Forbidden"})
                return
            self._send(200, {"code": "123456", "expires": now_iso(), "items": []})
            return
        self._send(404, {"title": "Not Found"})

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


def _matches(m: dict[str, Any], criteria: dict[str, Any]) -> bool:
    checks: list[bool] = []
    if criteria.get("sentTo"):
        checks.append(criteria["sentTo"].lower() in [a["email"].lower() for a in m["to"]])
    if criteria.get("sentFrom"):
        checks.append(criteria["sentFrom"].lower() in [a["email"].lower() for a in m["from"]])
    if criteria.get("subject"):
        checks.append(criteria["subject"].lower() in (m.get("subject") or "").lower())
    if criteria.get("body"):
        needle = criteria["body"].lower()
        hay = ((m.get("html") or {}).get("body") or "") + ((m.get("text") or {}).get("body") or "")
        checks.append(needle in hay.lower())
    if not checks:
        return True
    return any(checks) if criteria.get("match") == "ANY" else all(checks)


@pytest.fixture
def fake_mailosaur() -> Iterator[FakeMailosaur]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    fake = FakeMailosaur(url=f"http://127.0.0.1:{server.server_address[1]}")
    server.fake = fake  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MAILOSAUR_API_KEY",
        "MAILOSAUR_SERVER_ID",
        "MAILOSAUR_INBOX_ID",
        "MAILOSAUR_TIMEOUT",
        "MAILOSAUR_CLEANUP",
        "MAILOSAUR_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
