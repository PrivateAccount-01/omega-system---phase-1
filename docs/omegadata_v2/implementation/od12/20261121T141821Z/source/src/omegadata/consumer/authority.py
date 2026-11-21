"""Explicit in-memory, server-injected control capabilities. No default credential."""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime
from typing import Protocol

from omegadata.consumer.contracts import Capability, ConsumerError, utc


class CapabilityProvider(Protocol):
    def authenticate(self, token: str, at: datetime) -> Capability: ...


class StaticCapabilities:
    def __init__(self, entries: tuple[tuple[str, Capability], ...]):
        if (
            type(entries) is not tuple
            or not 1 <= len(entries) <= 64
            or len({d for d, c in entries}) != len(entries)
            or len({c.capability_id for d, c in entries}) != len(entries)
        ):
            raise ConsumerError("INVALID_REQUEST_CONTRACT")
        if any(
            not re.fullmatch("[a-f0-9]{64}", d) or type(c) is not Capability for d, c in entries
        ):
            raise ConsumerError("INVALID_REQUEST_CONTRACT")
        self._entries = entries

    def authenticate(self, token: str, at: datetime) -> Capability:
        utc(at)
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{16,256}", token):
            raise ConsumerError("CONSUMER_AUTHENTICATION_INVALID")
        digest = hashlib.sha256(token.encode()).hexdigest()
        found = None
        for expected, cap in self._entries:
            if hmac.compare_digest(expected, digest):
                found = cap
        if found is None or found.revoked or at < found.valid_from or at >= found.expires_at:
            raise ConsumerError("CONSUMER_AUTHENTICATION_INVALID")
        return found
