"""Client and inbox behaviour against the in-process fake Mailosaur API."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import API_KEY, SERVER_ID, FakeMailosaur, make_message
from pytest_mailosaur import (
    MailosaurAuthenticationError,
    MailosaurClient,
    MailosaurConfigError,
    MailosaurFeatureUnavailableError,
    MailosaurInbox,
    MailosaurNotFoundError,
    MailosaurPermissionError,
    MailosaurRateLimitError,
    MailosaurTimeoutError,
    SearchCriteria,
)


@pytest.fixture
def client(fake_mailosaur: FakeMailosaur) -> MailosaurClient:
    return MailosaurClient(API_KEY, base_url=fake_mailosaur.url)


@pytest.fixture
def inbox(client: MailosaurClient) -> MailosaurInbox:
    return MailosaurInbox(client, SERVER_ID, timeout=2)


def test_list_servers(client: MailosaurClient) -> None:
    assert client.list_servers()[0]["id"] == SERVER_ID


def test_wrong_key_gives_clear_401(fake_mailosaur: FakeMailosaur) -> None:
    bad = MailosaurClient("wrong", base_url=fake_mailosaur.url)
    with pytest.raises(MailosaurAuthenticationError, match="MAILOSAUR_API_KEY") as exc:
        bad.list_servers()
    assert exc.value.status_code == 401


def test_devices_403_explains_plan_limit(inbox: MailosaurInbox) -> None:
    with pytest.raises(MailosaurFeatureUnavailableError, match="trial accounts") as exc:
        inbox.get_totp("device1")
    assert exc.value.status_code == 403
    assert isinstance(exc.value, MailosaurPermissionError)
    with pytest.raises(MailosaurFeatureUnavailableError):
        inbox.totp_from_secret("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
    assert inbox.totp_from_secret("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", local=True).isdigit()


def test_devices_ok_when_plan_allows(
    client: MailosaurClient, fake_mailosaur: FakeMailosaur
) -> None:
    fake_mailosaur.devices_allowed = True
    assert client.get_device_otp("dev")["code"] == "123456"


def test_missing_message_404(client: MailosaurClient) -> None:
    with pytest.raises(MailosaurNotFoundError):
        client.get_message("does-not-exist")
    assert client.delete_message("does-not-exist") is False
    with pytest.raises(MailosaurNotFoundError):
        client.delete_message("does-not-exist", missing_ok=False)


def test_retries_on_429_with_retry_after(
    client: MailosaurClient, fake_mailosaur: FakeMailosaur
) -> None:
    fake_mailosaur.forced.append((429, {"Retry-After": "0"}))
    fake_mailosaur.forced.append((503, {}))
    assert client.list_servers()


def test_gives_up_after_retries(fake_mailosaur: FakeMailosaur) -> None:
    client = MailosaurClient(
        API_KEY, base_url=fake_mailosaur.url, max_retries=1, sleep=lambda s: None
    )
    fake_mailosaur.forced.extend([(429, {"Retry-After": "0"})] * 3)
    with pytest.raises(MailosaurRateLimitError):
        client.list_servers()


def test_generate_unique_addresses(inbox: MailosaurInbox) -> None:
    a = inbox.generate_email("Signup Flow")
    b = inbox.generate_email("Signup Flow")
    assert a != b
    assert a.startswith("test-signup-flow-") and a.endswith(f"@{SERVER_ID}.mailosaur.net")
    assert inbox.addresses == [a, b]
    assert inbox.address("billing") == f"billing@{SERVER_ID}.mailosaur.net"


def test_generate_email_includes_xdist_worker_prefix(
    inbox: MailosaurInbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw3")
    address = inbox.generate_email("Signup Flow")
    assert address.startswith("test-gw3-signup-flow-")
    assert address in inbox.addresses


def test_create_wait_extract(inbox: MailosaurInbox) -> None:
    to = inbox.generate_email("otp")
    created = inbox.create_message(
        to,
        subject="Your verification code",
        html='<p>Code: 482913</p><a href="https://example.com/verify?t=1">Verify</a>'
        '<a href="https://example.com/help">Help</a>',
        text="Code: 482913",
    )
    msg = inbox.wait_for_email(sent_to=to, subject_contains="verification")
    assert msg.id == created.id
    assert msg.extract_code() == "482913"
    assert msg.extract_link(contains="/verify") == "https://example.com/verify?t=1"


def test_wait_polls_until_delivery(inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur) -> None:
    to = inbox.generate_email("late")
    fake_mailosaur.deliver_later(make_message(to, subject="Late", codes=["111222"]), 0.3)
    started = time.monotonic()
    msg = inbox.wait_for_email(sent_to=to)
    assert msg.extract_code() == "111222"
    assert time.monotonic() - started >= 0.25
    assert fake_mailosaur.count_requests("POST", "/api/messages/search") >= 2


def test_wait_timeout_message(inbox: MailosaurInbox) -> None:
    with pytest.raises(MailosaurTimeoutError, match="No matching message arrived") as exc:
        inbox.wait_for_email(sent_to="nobody@x", timeout=0.3)
    assert "sentTo='nobody@x'" in str(exc.value)
    assert "last hour" in str(exc.value)


def test_wait_requires_criteria(inbox: MailosaurInbox) -> None:
    with pytest.raises(MailosaurConfigError, match="at least one criterion"):
        inbox.wait_for_message()


def test_received_after_is_sent(inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur) -> None:
    to = inbox.generate_email("ra")
    inbox.create_message(to, subject="x", text="y")
    since = datetime.now(timezone.utc) - timedelta(minutes=5)
    inbox.wait_for_email(sent_to=to, received_after=since)
    searches = [q for m, p, q in fake_mailosaur.requests if p == "/api/messages/search"]
    assert "receivedAfter" in searches[-1]


def test_search_list_and_match_any(inbox: MailosaurInbox) -> None:
    a = inbox.generate_email("s1")
    b = inbox.generate_email("s2")
    inbox.create_message(a, subject="Alpha", text="one")
    inbox.create_message(b, subject="Beta", text="two")
    assert [m.subject for m in inbox.search(sent_to=a)] == ["Alpha"]
    both = inbox.search(sent_to=a, subject_contains="Beta", match="ANY")
    assert {m.subject for m in both} == {"Alpha", "Beta"}
    assert len(inbox.list_messages()) == 2
    assert len(inbox.search(SearchCriteria(subject="Alpha"))) == 1


def test_cleanup_deletes_only_tracked(inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur) -> None:
    mine = inbox.generate_email("mine")
    inbox.create_message(mine, subject="mine", text="x")
    other = fake_mailosaur.add(make_message("someone-else@x", subject="other"))
    waited = inbox.generate_email("waited")
    fake_mailosaur.add(make_message(waited, subject="w"))
    inbox.wait_for_email(sent_to=waited)
    deleted = inbox.cleanup()
    assert len(deleted) == 2
    assert fake_mailosaur.ids() == {other["id"]}
    assert inbox.addresses == [] and inbox.message_ids == []


def test_delete_message_and_delete_all(
    inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur
) -> None:
    msg = inbox.create_message("a@x", subject="d", text="d")
    inbox.delete_message(msg)
    assert msg.id not in fake_mailosaur.ids()
    inbox.create_message("a@x", subject="d", text="d")
    inbox.delete_all()
    assert fake_mailosaur.ids() == set()


def test_message_delete_and_refresh(inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur) -> None:
    msg = inbox.create_message("a@x", subject="d", text="d")
    assert msg.refresh().id == msg.id
    msg.delete()
    assert msg.id not in fake_mailosaur.ids()


def test_download_attachment_returns_raw_bytes(
    inbox: MailosaurInbox, fake_mailosaur: FakeMailosaur
) -> None:
    payload = b"%PDF-1.4\x00\xff binary attachment\r\n"
    fake_mailosaur.files["att-1"] = payload
    message = make_message("a@x", subject="invoice attached")
    message["attachments"] = [
        {
            "id": "att-1",
            "fileName": "invoice.pdf",
            "contentType": "application/pdf",
            "length": len(payload),
        }
    ]
    fake_mailosaur.add(message)

    got = inbox.get_message(message["id"])
    assert got.attachments[0]["fileName"] == "invoice.pdf"
    assert got.download_attachment("att-1") == payload
    assert inbox.client.download_attachment("att-1") == payload


def test_download_attachment_missing_is_not_found(client: MailosaurClient) -> None:
    with pytest.raises(MailosaurNotFoundError):
        client.download_attachment("does-not-exist")
