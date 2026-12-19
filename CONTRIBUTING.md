# Contributing

Thanks for helping! Issues and pull requests are welcome.

## Setup

~~~bash
python -m venv .venv
. .venv/bin/activate
pip install -e . ruff mypy build twine pytest
~~~

## Checks

~~~bash
ruff check .
ruff format --check .
mypy
pytest
python -m build && twine check dist/*
~~~

`pytest` runs unit tests, tests against an in-process fake of the Mailosaur API, and plugin tests through pytest's `pytester`. Tests marked `live` call the real Mailosaur API and are skipped unless `MAILOSAUR_API_KEY` and `MAILOSAUR_SERVER_ID` are set:

~~~bash
pytest -m live
~~~

## Layout

| Path | What |
| --- | --- |
| `src/pytest_mailosaur/core/client.py` | REST client on `urllib` (retries, error mapping) |
| `src/pytest_mailosaur/core/criteria.py` | `SearchCriteria` and date helpers |
| `src/pytest_mailosaur/core/extract.py` | Code and link extraction, extractor registries |
| `src/pytest_mailosaur/core/registry.py` | Generic named registry |
| `src/pytest_mailosaur/core/message.py` | `MailosaurMessage` |
| `src/pytest_mailosaur/core/inbox.py` | `MailosaurInbox` helper and cleanup |
| `src/pytest_mailosaur/core/config.py` | Settings resolution |
| `src/pytest_mailosaur/core/totp.py` | Local TOTP |
| `src/pytest_mailosaur/plugin.py` | pytest options and fixtures |
| `tests/` | Unit, fake-API, pytester and live tests |

The core has no pytest imports, so it can be reused outside pytest.

## How to add a code extractor

1. Write a class with an `id` attribute and `extract(message, options) -> Sequence[str]`. `message` is the raw Mailosaur JSON; `plain_text(message)` gives searchable text.
2. Register it with `register_code_extractor(...)`, in your `conftest.py` for project-specific extractors, or in `core/extract.py` for built-in ones.
3. Add a unit test in `tests/test_extract.py`, and mention it in the README and `CHANGELOG.md` (*Unreleased*).

Link extractors follow the same pattern with `extract(message, options) -> Sequence[Link]` and `register_link_extractor(...)`.

## Pull request guidelines

- Use Conventional Commits (`feat:`, `fix:`, `docs:`).
- Add or update tests for behaviour changes.
- Keep runtime dependencies minimal (currently only `pytest`).
- Never commit API keys or inbox credentials.
- Do not rename released fixture names, options or registry ids.
