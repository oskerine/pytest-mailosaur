# pytest-mailosaur

pytest fixtures and helpers for [Mailosaur](https://mailosaur.com) email and SMS testing: unique test addresses per test, waiting for messages, verification-code (OTP) and magic-link extraction, and automatic cleanup.

> **Independent community project.** `pytest-mailosaur` is not made, endorsed or supported by Mailosaur. It talks to the public Mailosaur REST API with your own API key.

## Why

Testing sign-up, password-reset, magic-link and one-time-code flows means waiting for an email, finding the code or link in it, and cleaning up afterwards. This plugin gives you that in a few lines:

- `mailosaur_email`: a unique address for each test, such as `test-signup-3f9a1c2b@abcd1234.mailosaur.net`
- `mailosaur_inbox`: wait for, search, list, create and delete messages in your inbox
- `message.extract_code()` and `message.extract_link(contains=...)`: pull out the OTP or magic link
- automatic cleanup of the messages of each test, so the inbox stays tidy and tests stay independent
- clear errors for a wrong API key, a missing message, a timeout, and features your Mailosaur plan does not include

The only runtime dependency is `pytest` itself. HTTP uses the Python standard library.

## Installation

~~~bash
pip install pytest-mailosaur
~~~

pytest discovers the plugin automatically. Requires Python 3.10+ and pytest 8.0+.

## Quickstart

Set your credentials as environment variables (never commit the API key):

~~~bash
export MAILOSAUR_API_KEY="your-api-key"
export MAILOSAUR_SERVER_ID="abcd1234"   # the inbox ID, first part of abcd1234.mailosaur.net
~~~

~~~python
def test_signup_sends_verification_code(page, mailosaur_inbox, mailosaur_email):
    page.goto("https://staging.example.com/signup")
    page.fill("#email", mailosaur_email)
    page.click("text=Sign up")

    message = mailosaur_inbox.wait_for_email(
        sent_to=mailosaur_email, subject_contains="Verify", timeout=60
    )
    code = message.extract_code()

    page.fill("#code", code)
    page.click("text=Confirm")
    assert page.is_visible("text=Welcome")
~~~

`page` above is any browser driver you already use. The plugin only handles the email side.

## Magic links

~~~python
def test_password_reset_link(mailosaur_inbox, mailosaur_email):
    request_password_reset(mailosaur_email)

    message = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email, subject_contains="Reset")
    link = message.extract_link(contains="/reset-password")
    # or filter by domain or link text:
    # link = message.extract_link(domain="example.com", text_contains="reset")

    assert open_link(link).status_code == 200
~~~

## Attachments

~~~python
def test_invoice_attachment(mailosaur_inbox, mailosaur_email):
    request_invoice(mailosaur_email)
    message = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email, subject_contains="Invoice")

    attachment = message.attachments[0]
    assert attachment["fileName"] == "invoice.pdf"
    pdf = message.download_attachment(attachment["id"])
    assert pdf.startswith(b"%PDF-")
~~~

## Fixtures

| Fixture | Scope | What it gives you |
| --- | --- | --- |
| `mailosaur_settings` | session | Resolved settings (`api_key`, `server_id`, `timeout`, `cleanup`, `base_url`) |
| `mailosaur_client` | session | Low-level `MailosaurClient` for the REST API |
| `mailosaur_inbox` | function | `MailosaurInbox` helper for the configured inbox; cleans up after the test when cleanup is on |
| `mailosaur_email` | function | A unique address `test-<test name>-<random>@<inbox>.mailosaur.net`, tracked for cleanup |

Under `pytest-xdist`, `mailosaur_email` and `generate_email()` prefix the local part with the worker name (`test-gw0-signup-...`). Each test still tracks and cleans up only its own addresses.

### MailosaurInbox

| Method | Description |
| --- | --- |
| `generate_email(slug="test")` | New unique address, tracked for cleanup |
| `address(local_part)` | Any address at the inbox domain, e.g. `billing@abcd1234.mailosaur.net` |
| `wait_for_email(sent_to=..., subject_contains=..., sent_from=..., body_contains=..., received_after=..., timeout=..., match="ALL")` | Poll until a matching email arrives, return the newest match as `MailosaurMessage` |
| `wait_for_sms(sent_to, ...)` | Same for SMS sent to a Mailosaur number |
| `wait_for_message(criteria, ...)` | Wait using a `SearchCriteria` or dict |
| `search(...)` | Search without waiting; full messages, newest first |
| `list_messages()` | Message summaries in the inbox |
| `get_message(id)` | Fetch one message |
| `create_message(to, subject=..., text=..., html=..., send=False)` | Create a test message in the inbox (not sent anywhere unless `send=True`) |
| `delete_message(message)` / `delete_all()` | Delete one message / every message in the inbox |
| `get_totp(device_id)` | Current code of a saved Mailosaur Authenticator device (plan dependent) |
| `totp_from_secret(secret, local=False)` | Current TOTP for a base32 secret; `local=True` computes it without calling Mailosaur |
| `cleanup()` | Delete messages of this test (called automatically on teardown) |

Waiting uses Mailosaur's search API and follows the polling delay Mailosaur suggests in its `x-ms-delay` response header, like the official clients. By default only messages received in the last hour are considered; pass `received_after` to change that.

### MailosaurMessage

| Member | Description |
| --- | --- |
| `id`, `type`, `subject`, `received`, `sender`, `to`, `recipients` | Basic fields |
| `text`, `html`, `body` | Plain-text body, HTML body, and text (HTML converted to text if there is no text part) |
| `attachments`, `raw` | Attachment metadata (id, fileName, contentType, length) and the original JSON |
| `download_attachment(id)` | Download an attachment's raw bytes so tests can assert on its content; raises `MailosaurNotFoundError` for an unknown id |
| `extract_code(pattern=None)` | First verification code. Uses codes detected by Mailosaur, then standalone 4-8 digit numbers. With `pattern`, uses your regular expression (first capture group if present). Raises `MailosaurExtractionError` if nothing is found |
| `extract_codes(...)` | All codes found, or `[]` |
| `code` | First code or `None` |
| `extract_link(contains=None, pattern=None, *, domain=None, text_contains=None)` | First matching link URL; raises `MailosaurExtractionError` if none matches |
| `extract_links(...)`, `links` | All matching link URLs |
| `delete()`, `refresh()` | Delete or reload the message |

`MailosaurExtractionError` is an `AssertionError`, so a missing code or link fails the test with a message that lists what was found.

## Configuration

Priority: command line, then pytest configuration file, then environment variables, then defaults.

| Setting | CLI option | ini option | Environment variable | Default |
| --- | --- | --- | --- | --- |
| API key | `--mailosaur-api-key` | `mailosaur_api_key` | `MAILOSAUR_API_KEY` | required |
| Inbox ID | `--mailosaur-server-id` | `mailosaur_server_id` | `MAILOSAUR_SERVER_ID` or `MAILOSAUR_INBOX_ID` | required |
| Wait timeout (seconds) | `--mailosaur-timeout` | `mailosaur_timeout` | `MAILOSAUR_TIMEOUT` | `30` |
| Cleanup after each test | `--mailosaur-cleanup=true\|false` | `mailosaur_cleanup` | `MAILOSAUR_CLEANUP` | `true` |
| API base URL | `--mailosaur-base-url` | `mailosaur_base_url` | `MAILOSAUR_BASE_URL` | `https://mailosaur.com` |

In `pyproject.toml`:

~~~toml
[tool.pytest.ini_options]
mailosaur_server_id = "abcd1234"
mailosaur_timeout = "60"
~~~

The inbox ID may also be given as `abcd1234.mailosaur.net`.

### Cleanup

After each test, `mailosaur_inbox` deletes the messages it created or returned, plus any message sent to an address it generated or waited for during that test. Other messages in the inbox are left alone. Cleanup errors are reported as warnings and never hide the test result. Turn it off with `--mailosaur-cleanup=false` or `MAILOSAUR_CLEANUP=false` if you want to inspect the emails after a failure.

## Custom extractors

Code and link extraction go through registries. Add your own extractor for unusual formats:

~~~python
# conftest.py
import re
from collections.abc import Sequence
from typing import Any

from pytest_mailosaur import register_code_extractor
from pytest_mailosaur.core.extract import CodeOptions, plain_text


class WordCodes:
    id = "word-codes"

    def extract(self, message: Any, options: CodeOptions) -> Sequence[str]:
        return re.findall(r"passphrase: (\w+ \w+)", plain_text(message))


register_code_extractor(WordCodes())
~~~

~~~python
def test_word_code(mailosaur_inbox, mailosaur_email):
    message = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
    assert message.extract_code(extractors=["word-codes"]) == "purple tiger"
~~~

`register_link_extractor` works the same way for links. Registered link extractors run in addition to the built-in one.

The core package (`pytest_mailosaur.core`) does not import pytest, so it can be used from other test runners.

## Two-factor authentication (TOTP)

Mailosaur's Authenticator (devices) API is only included in some Mailosaur plans; trial accounts get HTTP 403. In that case `get_totp()` raises `MailosaurFeatureUnavailableError` with an explanation. You can always compute TOTP codes locally from the base32 shared secret:

~~~python
from pytest_mailosaur import totp

code = totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ").code
~~~

## Errors

| Exception | When |
| --- | --- |
| `MailosaurConfigError` | Missing API key or inbox ID, invalid option |
| `MailosaurAuthenticationError` | HTTP 401, wrong API key |
| `MailosaurPermissionError` | HTTP 403 |
| `MailosaurFeatureUnavailableError` | HTTP 403 from the Authenticator (devices) API |
| `MailosaurNotFoundError` | HTTP 404 |
| `MailosaurRateLimitError` | HTTP 429 after retries |
| `MailosaurTimeoutError` | No matching message before the timeout (also a `TimeoutError`) |
| `MailosaurExtractionError` | Requested code or link not found (also an `AssertionError`) |
| `MailosaurConnectionError` | Network error |

All inherit from `MailosaurError`. Requests that get 429 or 5xx are retried up to 3 times, honouring `Retry-After`.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

- SMS helpers: wait for an SMS by phone number, with examples
- Optional HTML report section listing messages received during each test
- Async client for pytest-asyncio suites

Suggestions are welcome in the issue tracker.

## Related projects

- [n8n-nodes-mailosaur](https://github.com/oskerine/n8n-nodes-mailosaur): community n8n node for Mailosaur (wait for emails, extract codes and links, TOTP)

## License

[MIT](LICENSE) © 2026 Al Tikhonou
