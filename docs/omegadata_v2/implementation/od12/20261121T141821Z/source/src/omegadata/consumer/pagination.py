"""Opaque server-side cursors, scoped and expiring; not signed authorization tokens."""

from __future__ import annotations

import re
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from omegadata.consumer.contracts import ConsumerError, RuntimePolicy

Key = tuple[str, str, str, str]


@dataclass(frozen=True)
class Position:
    binding: str
    last_key: Key
    expires_at: datetime


class CursorRegistry:
    def __init__(self, policy: RuntimePolicy):
        self._policy = policy
        self._entries: dict[str, Position] = {}
        self._lock = threading.Lock()

    def resume(self, cursor: str | None, binding: str, now: datetime) -> Key | None:
        if cursor is None:
            return None
        if not re.fullmatch(r"od12c1_[A-Za-z0-9_-]{43}", cursor):
            raise ConsumerError("PAGINATION_CURSOR_INVALID")
        with self._lock:
            p = self._entries.get(cursor)
            if p is None or p.binding != binding or now >= p.expires_at:
                raise ConsumerError("PAGINATION_CURSOR_INVALID")
            return p.last_key

    def issue(self, binding: str, key: Key, now: datetime, capability_expiry: datetime) -> str:
        with self._lock:
            for token in tuple(self._entries):
                if self._entries[token].expires_at <= now:
                    del self._entries[token]
            if len(self._entries) >= self._policy.maximum_cursors:
                raise ConsumerError("QUERY_RESOURCE_LIMIT")
            token = "od12c1_" + secrets.token_urlsafe(32)
            self._entries[token] = Position(
                binding,
                key,
                min(
                    now + timedelta(seconds=self._policy.cursor_lifetime_seconds), capability_expiry
                ),
            )
            return token
