from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from pytest_mailosaur import (
    MailosaurConfigError,
    SearchCriteria,
    build_criteria,
    poll_delay_ms,
    resolve_settings,
    totp,
)
from pytest_mailosaur.core.criteria import parse_datetime, to_iso8601
from pytest_mailosaur.core.inbox import MailosaurInbox, normalize_server_id, slugify


def test_poll_delay_uses_header_list() -> None:
    assert poll_delay_ms(None, 0) == 1000
    assert poll_delay_ms("100,200,400", 0) == 100
    assert poll_delay_ms("100,200,400", 1) == 200
    assert poll_delay_ms("100,200,400", 9) == 400
    assert poll_delay_ms("abc", 0) == 1000
    assert poll_delay_ms("", 3) == 1000


def test_build_criteria_aliases_and_errors() -> None:
    c = build_criteria(sent_to="a@x", subject_contains="Hi", match="ANY")
    assert c.to_payload() == {"sentTo": "a@x", "subject": "Hi", "match": "ANY"}
    assert build_criteria({"body_contains": "code"}).body == "code"
    assert build_criteria(SearchCriteria(body="b")).body == "b"
    assert SearchCriteria().is_empty()
    assert SearchCriteria().describe() == "(no criteria)"
    with pytest.raises(MailosaurConfigError):
        build_criteria(subject="a", subject_contains="b")
    with pytest.raises(MailosaurConfigError):
        build_criteria({"nope": "x"})
    with pytest.raises(MailosaurConfigError):
        build_criteria(sent_to="a", match="SOME")  # type: ignore[arg-type]


def test_datetime_parsing() -> None:
    dt = parse_datetime("2026-12-19T14:30:50.6781981Z")
    assert dt == datetime(2026, 12, 19, 14, 30, 50, 678198, tzinfo=timezone.utc)
    assert parse_datetime(None) is None
    assert parse_datetime("garbage") is None
    assert (
        to_iso8601(datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)) == "2026-01-02T03:04:05.000Z"
    )
    naive = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=7)))
    assert to_iso8601(naive) == "2026-01-01T20:04:05.000Z"


def test_settings_priority() -> None:
    env = {
        "MAILOSAUR_API_KEY": "env-key",
        "MAILOSAUR_INBOX_ID": "ENV12345",
        "MAILOSAUR_TIMEOUT": "5",
        "MAILOSAUR_CLEANUP": "no",
    }
    s = resolve_settings(env=env)
    assert (s.api_key, s.server_id, s.timeout, s.cleanup) == ("env-key", "env12345", 5.0, False)
    s = resolve_settings(env=env, ini={"api_key": "ini-key", "timeout": "7"})
    assert (s.api_key, s.timeout) == ("ini-key", 7.0)
    s = resolve_settings(env=env, ini={"api_key": "ini-key"}, cli={"api_key": "cli-key"})
    assert s.api_key == "cli-key"
    s = resolve_settings(env={})
    assert s.api_key is None and s.timeout == 30 and s.cleanup is True
    with pytest.raises(MailosaurConfigError, match="API key is not configured"):
        s.require_api_key()
    with pytest.raises(MailosaurConfigError, match="inbox ID is not configured"):
        s.require_server_id()
    with pytest.raises(MailosaurConfigError):
        resolve_settings(env={"MAILOSAUR_TIMEOUT": "soon"})
    with pytest.raises(MailosaurConfigError):
        resolve_settings(env={"MAILOSAUR_CLEANUP": "maybe"})
    with pytest.raises(MailosaurConfigError):
        resolve_settings(env={"MAILOSAUR_TIMEOUT": "-1"})


def test_server_id_normalization() -> None:
    assert normalize_server_id("ABCD1234") == "abcd1234"
    assert normalize_server_id("abcd1234.mailosaur.net") == "abcd1234"
    assert normalize_server_id("user@abcd1234.mailosaur.net") == "abcd1234"
    assert slugify("Test Signup [chromium]") == "test-signup-chromium"


def test_inbox_rejects_bad_server_id() -> None:
    with pytest.raises(MailosaurConfigError, match="Invalid Mailosaur inbox ID"):
        MailosaurInbox(None, "bad")  # type: ignore[arg-type]


def test_totp_rfc6238_vectors() -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp(secret, digits=8, at=59).code == "94287082"
    assert totp(secret, digits=8, at=1111111109).code == "07081804"
    assert totp(secret, digits=8, at=1234567890).code == "89005924"
    result = totp(secret, at=60)
    assert len(result.code) == 6 and result.expires_in == 30
    assert totp("gezd gnbv gy3t qojq gezd gnbv gy3t qojq", digits=8, at=59).code == "94287082"
    with pytest.raises(MailosaurConfigError):
        totp("not base32!!")
    with pytest.raises(MailosaurConfigError):
        totp(secret, algorithm="md5")
