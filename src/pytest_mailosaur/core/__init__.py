"""Framework-independent core: API client, inbox helper, messages, extractors."""

from .client import DEFAULT_BASE_URL, MailosaurClient, poll_delay_ms
from .config import MailosaurSettings, resolve_settings
from .criteria import SearchCriteria, build_criteria
from .errors import (
    MailosaurAPIError,
    MailosaurAuthenticationError,
    MailosaurConfigError,
    MailosaurConnectionError,
    MailosaurError,
    MailosaurExtractionError,
    MailosaurFeatureUnavailableError,
    MailosaurNotFoundError,
    MailosaurPermissionError,
    MailosaurRateLimitError,
    MailosaurTimeoutError,
)
from .extract import (
    CodeExtractor,
    Link,
    LinkExtractor,
    code_extractors,
    extract_codes,
    extract_links,
    link_extractors,
    register_code_extractor,
    register_link_extractor,
)
from .inbox import MailosaurInbox
from .message import Address, MailosaurMessage
from .registry import Registry, RegistryError
from .totp import Totp, totp

__all__ = [
    "DEFAULT_BASE_URL",
    "Address",
    "CodeExtractor",
    "Link",
    "LinkExtractor",
    "MailosaurAPIError",
    "MailosaurAuthenticationError",
    "MailosaurClient",
    "MailosaurConfigError",
    "MailosaurConnectionError",
    "MailosaurError",
    "MailosaurExtractionError",
    "MailosaurFeatureUnavailableError",
    "MailosaurInbox",
    "MailosaurMessage",
    "MailosaurNotFoundError",
    "MailosaurPermissionError",
    "MailosaurRateLimitError",
    "MailosaurSettings",
    "MailosaurTimeoutError",
    "Registry",
    "RegistryError",
    "SearchCriteria",
    "Totp",
    "build_criteria",
    "code_extractors",
    "extract_codes",
    "extract_links",
    "link_extractors",
    "poll_delay_ms",
    "register_code_extractor",
    "register_link_extractor",
    "resolve_settings",
    "totp",
]
