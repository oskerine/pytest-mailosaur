"""Plugin tests through pytest's pytester: discovery, options, cleanup, failure messages."""

from __future__ import annotations

import re

import pytest

from conftest import API_KEY, SERVER_ID, FakeMailosaur, make_message

EMAIL_RE = re.compile(rf"test-[a-z0-9-]+-[0-9a-f]{{8}}@{SERVER_ID}\.mailosaur\.net")


@pytest.fixture(autouse=True)
def _clean_env(clean_env: None) -> None:
    pass


def configure_env(
    monkeypatch: pytest.MonkeyPatch, fake: FakeMailosaur, **extra: str | None
) -> None:
    values: dict[str, str | None] = {
        "MAILOSAUR_API_KEY": API_KEY,
        "MAILOSAUR_SERVER_ID": SERVER_ID,
        "MAILOSAUR_BASE_URL": fake.url,
        "MAILOSAUR_TIMEOUT": "2",
    }
    values.update(extra)
    for k, v in values.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


def test_fixtures_are_discovered(pytester: pytest.Pytester) -> None:
    result = pytester.runpytest("--fixtures")
    out = result.stdout.str()
    for name in ("mailosaur_client", "mailosaur_inbox", "mailosaur_email", "mailosaur_settings"):
        assert name in out
    help_result = pytester.runpytest("--help")
    help_text = help_result.stdout.str()
    for flag in ("--mailosaur-timeout", "--mailosaur-server-id", "--mailosaur-cleanup"):
        assert flag in help_text


def test_unique_email_and_cleanup(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur)
    keep = fake_mailosaur.add(make_message("unrelated@example.com", subject="keep me"))
    pytester.makepyfile(
        f"""
        import re
        from conftest import make_message

        SEEN = []

        def test_signup_flow(mailosaur_inbox, mailosaur_email):
            assert re.fullmatch(r"{EMAIL_RE.pattern}", mailosaur_email), mailosaur_email
            assert "signup-flow" in mailosaur_email
            SEEN.append(mailosaur_email)
            mailosaur_inbox.create_message(
                mailosaur_email,
                subject="Confirm your email",
                html='<p>Your code is 482913</p><a href="https://example.com/verify?t=9">Verify</a>',
            )
            msg = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
            assert msg.extract_code() == "482913"
            assert msg.extract_link(contains="verify") == "https://example.com/verify?t=9"

        def test_second_test_gets_another_address(mailosaur_email, mailosaur_inbox):
            assert mailosaur_email not in SEEN
            # the previous test's message was cleaned up
            subjects = [m["subject"] for m in mailosaur_inbox.list_messages()]
            assert subjects == ["keep me"], subjects
        """
    )
    pytester.syspathinsert(pytester.path.parent)
    result = pytester.runpytest("-p", "no:cacheprovider", "-v")
    result.assert_outcomes(passed=2)
    assert fake_mailosaur.ids() == {keep["id"]}


def test_cleanup_runs_after_failed_test(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur)
    pytester.makepyfile(
        """
        def test_fails(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.create_message(mailosaur_email, subject="x", text="code 123456")
            assert False
        """
    )
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(failed=1)
    assert fake_mailosaur.ids() == set()


def test_cleanup_can_be_disabled_by_env_and_cli(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur, MAILOSAUR_CLEANUP="false")
    pytester.makepyfile(
        """
        def test_one(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.create_message(mailosaur_email, subject="x", text="y")
        """
    )
    pytester.runpytest("-p", "no:cacheprovider").assert_outcomes(passed=1)
    assert len(fake_mailosaur.ids()) == 1

    monkeypatch.setenv("MAILOSAUR_CLEANUP", "true")
    pytester.runpytest("-p", "no:cacheprovider", "--mailosaur-cleanup=false").assert_outcomes(
        passed=1
    )
    assert len(fake_mailosaur.ids()) == 2

    pytester.runpytest("-p", "no:cacheprovider").assert_outcomes(passed=1)
    # cleanup only removes messages of addresses created in that test, so the two earlier
    # messages (cleanup disabled) stay, and only the third run's message is deleted
    assert len(fake_mailosaur.ids()) == 2


def test_ini_options(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur, MAILOSAUR_API_KEY=None, MAILOSAUR_SERVER_ID=None)
    pytester.makeini(
        f"""
        [pytest]
        mailosaur_api_key = {API_KEY}
        mailosaur_server_id = {SERVER_ID}.mailosaur.net
        mailosaur_base_url = {fake_mailosaur.url}
        mailosaur_timeout = 1
        """
    )
    pytester.makepyfile(
        """
        def test_ini(mailosaur_inbox, mailosaur_settings):
            assert mailosaur_inbox.server_id == "abcd1234"
            assert mailosaur_settings.timeout == 1
            assert mailosaur_inbox.domain == "abcd1234.mailosaur.net"
        """
    )
    pytester.runpytest("-p", "no:cacheprovider").assert_outcomes(passed=1)


def test_cli_overrides_env_timeout(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur, MAILOSAUR_TIMEOUT="20")
    pytester.makepyfile(
        """
        import time
        def test_timeout(mailosaur_inbox, mailosaur_email):
            start = time.monotonic()
            try:
                mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
            except TimeoutError:
                pass
            assert time.monotonic() - start < 5
        """
    )
    pytester.runpytest("-p", "no:cacheprovider", "--mailosaur-timeout", "0.5").assert_outcomes(
        passed=1
    )


def test_missing_configuration_message(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        """
        def test_needs_key(mailosaur_client):
            pass
        """
    )
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*Mailosaur API key is not configured*MAILOSAUR_API_KEY*"])


def test_missing_inbox_message(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur, MAILOSAUR_SERVER_ID=None)
    pytester.makepyfile(
        """
        def test_needs_inbox(mailosaur_inbox):
            pass
        """
    )
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*Mailosaur inbox ID is not configured*MAILOSAUR_SERVER_ID*"])


def test_timeout_and_extraction_failure_messages(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur)
    pytester.makepyfile(
        """
        def test_never_arrives(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.wait_for_email(sent_to=mailosaur_email, timeout=0.3)

        def test_no_code(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.create_message(mailosaur_email, subject="Hello", text="No code here")
            msg = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
            msg.extract_code(pattern=r"PIN-(\\d+)")

        def test_no_link(mailosaur_inbox, mailosaur_email):
            mailosaur_inbox.create_message(
                mailosaur_email, subject="Links", html='<a href="https://example.com/a">A</a>'
            )
            msg = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
            msg.extract_link(contains="/reset")
        """
    )
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(failed=3)
    result.stdout.fnmatch_lines(
        [
            "*MailosaurTimeoutError: No matching message arrived*",
            "*MailosaurExtractionError: No verification code found*",
            "*MailosaurExtractionError: No link found*https://example.com/a*",
        ]
    )
    assert fake_mailosaur.ids() == set()


def test_bad_api_key_failure_message(
    pytester: pytest.Pytester, fake_mailosaur: FakeMailosaur, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_env(monkeypatch, fake_mailosaur, MAILOSAUR_API_KEY="bad-secret-key")
    pytester.makepyfile(
        """
        def test_auth(mailosaur_client):
            mailosaur_client.list_servers()
        """
    )
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*Mailosaur rejected the API key (401*"])
    assert "bad-secret-key" not in result.stdout.str()
