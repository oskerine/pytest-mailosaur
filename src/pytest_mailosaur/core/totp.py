"""Local TOTP (RFC 6238) generation, so 2FA tests work without Mailosaur's Authenticator API."""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass

from .errors import MailosaurConfigError

_DIGESTS = {"sha1": hashlib.sha1, "sha256": hashlib.sha256, "sha512": hashlib.sha512}


@dataclass(frozen=True)
class Totp:
    code: str
    expires_in: int
    """Seconds until this code expires."""


def _decode_secret(secret: str) -> bytes:
    cleaned = "".join(secret.split()).replace("-", "").upper()
    cleaned += "=" * (-len(cleaned) % 8)
    try:
        return base64.b32decode(cleaned, casefold=True)
    except (ValueError, TypeError) as err:
        raise MailosaurConfigError("The TOTP shared secret is not valid base32") from err


def totp(
    secret: str,
    *,
    digits: int = 6,
    period: int = 30,
    algorithm: str = "sha1",
    at: float | None = None,
) -> Totp:
    """Compute the current TOTP code for a base32 shared secret."""
    digest = _DIGESTS.get(algorithm.lower())
    if digest is None:
        raise MailosaurConfigError(f"Unsupported TOTP algorithm {algorithm!r}")
    if not 1 <= digits <= 10 or period <= 0:
        raise MailosaurConfigError("digits must be 1-10 and period must be positive")
    now = time.time() if at is None else at
    counter = int(now // period)
    mac = hmac.new(_decode_secret(secret), struct.pack(">Q", counter), digest).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    code = str(value % (10**digits)).zfill(digits)
    return Totp(code=code, expires_in=int(period - (now % period)))
