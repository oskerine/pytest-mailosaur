"""Verification-code and link extraction, with registries for custom extractors."""

from __future__ import annotations

import html as html_lib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from .criteria import link_domain
from .registry import Registry

Message = Mapping[str, Any]


@runtime_checkable
class CodeExtractor(Protocol):
    """Finds verification codes in a raw Mailosaur message."""

    @property
    def id(self) -> str: ...

    def extract(self, message: Message, options: CodeOptions) -> Sequence[str]: ...


@runtime_checkable
class LinkExtractor(Protocol):
    """Finds links in a raw Mailosaur message."""

    @property
    def id(self) -> str: ...

    def extract(self, message: Message, options: LinkOptions) -> Sequence[Link]: ...


@dataclass(frozen=True)
class CodeOptions:
    """Options passed to code extractors. pattern is a user supplied regular expression."""

    pattern: str | re.Pattern[str] | None = None


@dataclass(frozen=True)
class Link:
    href: str
    text: str = ""


@dataclass(frozen=True)
class LinkOptions:
    """Filters for links. domain matches the host or any subdomain of it."""

    contains: str | None = None
    pattern: str | re.Pattern[str] | None = None
    domain: str | None = None
    text_contains: str | None = None


def to_regex(pattern: str | re.Pattern[str], flags: int = 0) -> re.Pattern[str]:
    """Compile a pattern. A string written as /regex/flags is read as a literal with flags."""
    if isinstance(pattern, re.Pattern):
        return pattern
    m = re.fullmatch(r"/(.*)/([aimsux]*)", pattern.strip(), flags=re.S)
    if m:
        extra = 0
        for ch in m.group(2):
            extra |= getattr(re, ch.upper(), 0)
        return re.compile(m.group(1), flags | extra)
    return re.compile(pattern, flags)


def _unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def plain_text(message: Message) -> str:
    """Text body if present, otherwise the HTML body with tags removed."""
    text = message.get("text") or {}
    if isinstance(text, Mapping) and text.get("body"):
        return str(text["body"])
    html = message.get("html") or {}
    if isinstance(html, Mapping) and html.get("body"):
        return html_to_text(str(html["body"]))
    return ""


def _regex_all(text: str, regex: re.Pattern[str]) -> list[str]:
    out: list[str] = []
    for m in regex.finditer(text):
        if m.groups():
            value = next((g for g in m.groups() if g is not None), m.group(0))
        else:
            value = m.group(0)
        out.append(value)
    return out


def _detected_codes(message: Message) -> list[str]:
    found: list[str] = []
    for part in ("html", "text"):
        content = message.get(part) or {}
        if isinstance(content, Mapping):
            for code in content.get("codes") or []:
                if isinstance(code, Mapping) and code.get("value") is not None:
                    found.append(str(code["value"]))
    return _unique(found)


@dataclass(frozen=True)
class DetectedCodes:
    """Codes Mailosaur detected itself (html.codes / text.codes)."""

    id: str = "mailosaur"

    def extract(self, message: Message, options: CodeOptions) -> Sequence[str]:
        return _detected_codes(message)


@dataclass(frozen=True)
class PatternCodes:
    """Matches of options.pattern in the message text (first capture group if present)."""

    id: str = "pattern"

    def extract(self, message: Message, options: CodeOptions) -> Sequence[str]:
        if options.pattern is None:
            return []
        return _unique(_regex_all(plain_text(message), to_regex(options.pattern)))


@dataclass(frozen=True)
class DigitCodes:
    """Standalone numbers of 4 to 8 digits in the message text."""

    id: str = "digits"

    def extract(self, message: Message, options: CodeOptions) -> Sequence[str]:
        return _unique(_regex_all(plain_text(message), re.compile(r"(?<![\d-])\d{4,8}(?![\d-])")))


@dataclass(frozen=True)
class MessageLinks:
    """Links Mailosaur found in the HTML body, then in the text body."""

    id: str = "message"

    def extract(self, message: Message, options: LinkOptions) -> Sequence[Link]:
        links: list[Link] = []
        for part in ("html", "text"):
            content = message.get(part) or {}
            if isinstance(content, Mapping):
                for link in content.get("links") or []:
                    if isinstance(link, Mapping) and link.get("href"):
                        links.append(Link(str(link["href"]), str(link.get("text") or "")))
        seen: set[str] = set()
        out: list[Link] = []
        for link in links:
            if link.href not in seen:
                seen.add(link.href)
                out.append(link)
        return out


code_extractors: Registry[CodeExtractor] = Registry("code extractor")
code_extractors.register_all([DetectedCodes(), PatternCodes(), DigitCodes()])

link_extractors: Registry[LinkExtractor] = Registry("link extractor")
link_extractors.register(MessageLinks())


def register_code_extractor(extractor: CodeExtractor, *, replace: bool = False) -> CodeExtractor:
    """Register a custom code extractor (an object with id and extract(message, options))."""
    return code_extractors.register(extractor, replace=replace)


def register_link_extractor(extractor: LinkExtractor, *, replace: bool = False) -> LinkExtractor:
    """Register a custom link extractor (an object with id and extract(message, options))."""
    return link_extractors.register(extractor, replace=replace)


def extract_codes(
    message: Message,
    *,
    pattern: str | re.Pattern[str] | None = None,
    extractors: Sequence[str] | None = None,
) -> list[str]:
    """Return codes found in the message, best first.

    With a pattern, only that pattern is used. Otherwise codes detected by Mailosaur are used,
    falling back to standalone 4-8 digit numbers. Pass extractor ids to choose the order.
    """
    if extractors is None:
        order = ["pattern"] if pattern is not None else ["mailosaur", "digits"]
    else:
        order = list(extractors)
    options = CodeOptions(pattern=pattern)
    for extractor_id in order:
        codes = _unique(code_extractors.get(extractor_id).extract(message, options))
        if codes:
            return codes
    return []


def filter_links(links: Iterable[Link], options: LinkOptions) -> list[Link]:
    regex = to_regex(options.pattern) if options.pattern is not None else None
    domain = options.domain.lower().lstrip(".") if options.domain else None
    out: list[Link] = []
    for link in links:
        href = link.href
        if options.contains is not None and options.contains not in href:
            continue
        if regex is not None and not regex.search(href):
            continue
        if domain is not None:
            host = link_domain(href)
            if host != domain and not host.endswith("." + domain):
                continue
        if options.text_contains is not None and (
            options.text_contains.lower() not in link.text.lower()
        ):
            continue
        out.append(link)
    return out


def extract_link_objects(
    message: Message,
    *,
    contains: str | None = None,
    pattern: str | re.Pattern[str] | None = None,
    domain: str | None = None,
    text_contains: str | None = None,
    extractors: Sequence[str] | None = None,
) -> list[Link]:
    options = LinkOptions(
        contains=contains, pattern=pattern, domain=domain, text_contains=text_contains
    )
    order = list(extractors) if extractors is not None else link_extractors.ids()
    links: list[Link] = []
    for extractor_id in order:
        links.extend(link_extractors.get(extractor_id).extract(message, options))
    return filter_links(links, options)


def extract_links(message: Message, **kwargs: Any) -> list[str]:
    """Return link URLs found in the message, optionally filtered (see extract_link_objects)."""
    return _unique(link.href for link in extract_link_objects(message, **kwargs))


@dataclass
class Extracted:
    codes: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    @property
    def code(self) -> str | None:
        return self.codes[0] if self.codes else None

    @property
    def link(self) -> str | None:
        return self.links[0] if self.links else None


def extract(
    message: Message,
    *,
    code_pattern: str | re.Pattern[str] | None = None,
    link_contains: str | None = None,
) -> Extracted:
    return Extracted(
        codes=extract_codes(message, pattern=code_pattern),
        links=extract_links(message, contains=link_contains),
    )
