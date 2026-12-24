# Changelog

## Unreleased

## 0.2.0 (2026-12-24)

- pytest-xdist: generated addresses include the worker name in their local part (`test-gw0-...`) for easier log correlation; cleanup remains per test.
- Attachment downloads: `message.download_attachment(id)` and
  `client.download_attachment(id)` return the raw bytes from
  `/api/files/attachments/{id}`; `Response.raw` keeps binary content while
  JSON endpoints continue to use the decoded `body`.

## 0.1.0 (2026-12-19)

First release.

- pytest fixtures: `mailosaur_client` (session), `mailosaur_inbox`, `mailosaur_email` (unique address per test), `mailosaur_settings`.
- Configuration from CLI options, pytest ini options and environment variables (`MAILOSAUR_API_KEY`, `MAILOSAUR_SERVER_ID` / `MAILOSAUR_INBOX_ID`, `MAILOSAUR_TIMEOUT`, `MAILOSAUR_CLEANUP`, `MAILOSAUR_BASE_URL`).
- Waiting for messages through Mailosaur's search API, following the `x-ms-delay` polling hint; retries on 429 and 5xx.
- Verification-code and link extraction with custom patterns and substring, regex, domain and link-text filters; registries for custom extractors.
- Automatic cleanup of each test's messages.
- Clear errors for 401, 403 (including the Authenticator API on plans without it), 404, 429 and timeouts.
- Local TOTP generation (RFC 6238) for 2FA tests.
- Standard-library HTTP client; pytest is the only runtime dependency.
