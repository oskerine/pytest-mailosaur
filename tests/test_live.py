"""Live end-to-end tests against a real Mailosaur inbox.

Skipped unless MAILOSAUR_API_KEY and MAILOSAUR_SERVER_ID (or MAILOSAUR_INBOX_ID) are set.
Messages are created inside the inbox with Mailosaur's create-message API (send=false),
so no email is sent to anyone.
"""

from __future__ import annotations

import os
import time

import pytest

from pytest_mailosaur import (
    MailosaurClient,
    MailosaurFeatureUnavailableError,
    MailosaurInbox,
    SearchCriteria,
)

pytestmark = pytest.mark.live

API_KEY = os.environ.get("MAILOSAUR_API_KEY")
SERVER_ID = os.environ.get("MAILOSAUR_SERVER_ID") or os.environ.get("MAILOSAUR_INBOX_ID")

if not (API_KEY and SERVER_ID):
    pytest.skip("live Mailosaur credentials not set", allow_module_level=True)


@pytest.fixture
def live_client() -> MailosaurClient:
    assert API_KEY
    return MailosaurClient(API_KEY)


@pytest.fixture
def live_inbox(live_client: MailosaurClient) -> MailosaurInbox:
    assert SERVER_ID
    return MailosaurInbox(live_client, SERVER_ID, timeout=30)


def _messages_to(client: MailosaurClient, address: str) -> list[str]:
    assert SERVER_ID
    found = client.search_messages(SERVER_ID, SearchCriteria(sent_to=address))
    return [str(m["id"]) for m in found]


def test_live_otp_and_magic_link(live_inbox: MailosaurInbox, live_client: MailosaurClient) -> None:
    address = live_inbox.generate_email("live-otp")
    created = live_inbox.create_message(
        address,
        subject="Verify your account",
        html=(
            "<p>Welcome! Your verification code is <b>482913</b>.</p>"
            '<p><a href="https://example.com/verify?token=live-abc123">Verify email</a></p>'
            '<p><a href="https://example.com/unsubscribe">Unsubscribe</a></p>'
        ),
        text="Your verification code is 482913. Verify: https://example.com/verify?token=live-abc123",
    )
    try:
        started = time.monotonic()
        msg = live_inbox.wait_for_email(sent_to=address, subject_contains="Verify")
        assert msg.id == created.id
        assert msg.extract_code() == "482913"
        assert msg.extract_code(pattern=r"code is (\d{6})") == "482913"
        link = msg.extract_link(contains="/verify")
        assert link == "https://example.com/verify?token=live-abc123"
        assert msg.extract_link(domain="example.com", text_contains="verify") == link
        assert "https://example.com/unsubscribe" in msg.links
        print(f"live wait took {time.monotonic() - started:.2f}s; code and link extracted")
    finally:
        deleted = live_inbox.cleanup()
    assert created.id in deleted
    assert _messages_to(live_client, address) == []


def test_live_plugin_fixture_cleanup(
    pytester: pytest.Pytester, live_client: MailosaurClient
) -> None:
    """Run a real pytest session that uses the fixtures, and check auto-cleanup."""
    pytester.makepyfile(
        """
        def test_signup(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.create_message(
                mailosaur_email,
                subject="Your sign-up code",
                html='<p>Code 482913</p><a href="https://example.com/magic?t=1">Sign in</a>',
            )
            msg = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
            assert msg.extract_code() == "482913"
            assert msg.extract_link(contains="/magic") == "https://example.com/magic?t=1"
            with open("address.txt", "w") as fh:
                fh.write(mailosaur_email + " " + msg.id)
        """
    )
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-s")
    result.assert_outcomes(passed=1)
    address, message_id = (pytester.path / "address.txt").read_text().split()
    remaining = _messages_to(live_client, address)
    if message_id in remaining:  # pragma: no cover - only if cleanup failed
        live_client.delete_message(message_id)
    assert remaining == []


def test_live_authenticator_api_status(live_client: MailosaurClient) -> None:
    """Trial accounts get 403 on the Authenticator API; the error must explain why."""
    try:
        devices = live_client.list_devices()
    except MailosaurFeatureUnavailableError as err:
        assert "trial" in str(err)
        print("Authenticator API: 403 on this account, clear error raised")
    else:
        print(f"Authenticator API: available, {len(devices)} devices")
