from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from conftest import make_message
from pytest_mailosaur import (
    Link,
    MailosaurExtractionError,
    MailosaurMessage,
    RegistryError,
    code_extractors,
    extract_codes,
    extract_links,
    link_extractors,
    register_code_extractor,
    register_link_extractor,
)
from pytest_mailosaur.core.extract import CodeOptions, LinkOptions, html_to_text, to_regex

SIGNUP_HTML = (
    "<p>Welcome!</p><p>Your code is <b>482913</b></p>"
    '<a href="https://app.example.com/verify?token=abc">Verify email</a>'
    '<a href="https://example.com/unsubscribe">Unsubscribe</a>'
)


@pytest.fixture(autouse=True)
def restore_registries() -> Iterator[None]:
    codes = list(code_extractors)
    links = list(link_extractors)
    yield
    for cid in code_extractors.ids():
        if code_extractors.get(cid) not in codes:
            code_extractors.unregister(cid)
    for lid in link_extractors.ids():
        if link_extractors.get(lid) not in links:
            link_extractors.unregister(lid)


def test_detected_codes_first() -> None:
    msg = make_message("a@x", text="order 12345678 code 482913", codes=["482913"])
    assert extract_codes(msg) == ["482913"]


def test_digits_fallback_when_nothing_detected() -> None:
    msg = make_message("a@x", text="Your login code: 7712. Ref 12.")
    assert extract_codes(msg) == ["7712"]


def test_digits_ignore_hyphenated_numbers() -> None:
    msg = make_message("a@x", text="Call 555-0100 now. Code 246810.")
    assert extract_codes(msg) == ["246810"]


def test_custom_pattern_with_group() -> None:
    msg = make_message("a@x", text="Use ABC-XY12 to sign in", codes=["9999"])
    assert extract_codes(msg, pattern=r"ABC-([A-Z0-9]+)") == ["XY12"]


def test_slash_pattern_with_flags() -> None:
    msg = make_message("a@x", text="code: ab12cd")
    assert extract_codes(msg, pattern="/CODE: ([a-z0-9]+)/i") == ["ab12cd"]
    assert to_regex("/a/i").flags & 2


def test_html_only_body_is_searched() -> None:
    msg = make_message("a@x", html="<p>Your code is <b>556677</b></p>")
    assert extract_codes(msg) == ["556677"]
    assert html_to_text("<style>p{}</style><p>a&nbsp;b</p>") == "a b"


def test_links_and_filters() -> None:
    msg = make_message(
        "a@x",
        html=SIGNUP_HTML,
        links=[
            ("https://app.example.com/verify?token=abc", "Verify email"),
            ("https://example.com/unsubscribe", "Unsubscribe"),
        ],
    )
    m = MailosaurMessage(msg)
    assert m.links == [
        "https://app.example.com/verify?token=abc",
        "https://example.com/unsubscribe",
    ]
    assert m.extract_link(contains="/verify") == "https://app.example.com/verify?token=abc"
    assert m.extract_link(pattern=r"token=") == "https://app.example.com/verify?token=abc"
    assert m.extract_link(domain="app.example.com").startswith("https://app.example.com/")
    assert m.extract_links(domain="example.com") == m.links
    assert m.extract_link(text_contains="verify") == "https://app.example.com/verify?token=abc"
    assert m.extract_links(contains="nothing-here") == []


def test_extract_errors_are_assertion_errors() -> None:
    m = MailosaurMessage(make_message("a@x", subject="Empty", text="no codes here"))
    with pytest.raises(MailosaurExtractionError, match="No verification code") as exc:
        m.extract_code()
    assert isinstance(exc.value, AssertionError)
    with pytest.raises(MailosaurExtractionError, match="No link found"):
        m.extract_link(contains="verify")


def test_message_fields() -> None:
    raw = make_message("to@x", subject="Subj", text="plain", html="<p>html</p>", sender="s@x")
    m = MailosaurMessage(raw)
    assert m.subject == "Subj"
    assert m.text == "plain"
    assert m.html == "<p>html</p>"
    assert m.body == "plain"
    assert m.recipients == ["to@x"]
    assert str(m.sender[0]) == "s@x"
    assert m.received is not None and m.received.tzinfo is not None
    assert m.type == "Email"
    assert "MailosaurMessage" in repr(m)
    assert m.code is None


class PrefixedCodes:
    id = "prefixed"

    def extract(self, message: Any, options: CodeOptions) -> Sequence[str]:
        return ["CUSTOM"]


class UpperLinks:
    id = "upper"

    def extract(self, message: Any, options: LinkOptions) -> Sequence[Link]:
        return [Link("https://custom.example.org/X")]


def test_custom_extractors_can_be_registered() -> None:
    register_code_extractor(PrefixedCodes())
    register_link_extractor(UpperLinks())
    msg = make_message("a@x", text="code 111222", codes=["111222"])
    assert extract_codes(msg, extractors=["prefixed"]) == ["CUSTOM"]
    assert "https://custom.example.org/X" in extract_links(msg)
    with pytest.raises(RegistryError, match="already registered"):
        register_code_extractor(PrefixedCodes())
    register_code_extractor(PrefixedCodes(), replace=True)
    with pytest.raises(RegistryError, match="No code extractor"):
        code_extractors.get("missing")


def test_registry_rejects_empty_id() -> None:
    class Empty:
        id = ""

        def extract(self, message: Any, options: CodeOptions) -> Sequence[str]:
            return []

    with pytest.raises(RegistryError):
        register_code_extractor(Empty())
    with pytest.raises(RegistryError):
        code_extractors.unregister("nope")
