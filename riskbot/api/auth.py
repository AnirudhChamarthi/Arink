"""Bearer-token authentication, scopes and per-token rate limiting for the ``/v2`` API.

Configuration (environment, read by :meth:`ApiSettings.from_env`)
-----------------------------------------------------------------
``RISKBOT_API_TOKENS``    comma-separated ``token:scope1|scope2`` entries; scopes are ``read``, ``run``, ``review``.
``RISKBOT_AUTH``          ``off`` disables authentication (local development only); ``on`` (default) requires it.
``RISKBOT_RATE_LIMIT``    requests per minute per token (default 60; ``0`` disables the limit).
``RISKBOT_CORS_ORIGINS``  comma-separated origins overriding ``DEFAULT_CORS_ORIGINS``.

Auth is **required by default**: with no tokens configured and auth not explicitly off, every route except
``GET /v2/health`` answers 401. Clients send ``Authorization: Bearer <token>``. Tokens are compared with
``hmac.compare_digest`` and are never logged or echoed; the rate limiter keys on a SHA-256 digest.

``ErrorBody.code`` has no auth-specific values, so 401, 403 and 429 use ``validation_failed`` and carry
the machine-readable reason in ``details["reason"]`` (``unauthorized``, ``forbidden``, ``rate_limited``).
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

SCOPES = frozenset({"read", "run", "review"})
DEFAULT_RATE_LIMIT = 60
RATE_WINDOW_SECONDS = 60.0


class ConfigError(ValueError):
    """Invalid auth configuration. Messages never contain token values."""


class ApiAuthError(Exception):
    """Raised by the auth dependencies; rendered as an ``ErrorBody`` by the handler in ``create_app``."""

    def __init__(self, status: int, reason: str, message: str, headers: dict[str, str] | None = None,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message
        self.headers = headers or {}
        self.details = {"reason": reason, **(details or {})}


def parse_tokens(raw: str) -> dict[str, frozenset[str]]:
    """Parse ``token:scope1|scope2,token2:scope`` into ``{token: scopes}``."""
    tokens: dict[str, frozenset[str]] = {}
    for i, entry in enumerate(e.strip() for e in raw.split(",")):
        if not entry:
            continue
        token, sep, scope_part = entry.rpartition(":")
        scopes = frozenset(s.strip() for s in scope_part.split("|") if s.strip())
        if not sep or not token:
            raise ConfigError(f"RISKBOT_API_TOKENS entry {i + 1} must look like 'token:scope1|scope2'")
        unknown = scopes - SCOPES
        if not scopes or unknown:
            raise ConfigError(
                f"RISKBOT_API_TOKENS entry {i + 1} needs scopes from {sorted(SCOPES)}"
                + (f"; unknown: {sorted(unknown)}" if unknown else "")
            )
        tokens[token] = tokens.get(token, frozenset()) | scopes
    return tokens


@dataclass(frozen=True)
class ApiSettings:
    """Immutable API security configuration. ``repr`` hides the tokens."""

    auth_enabled: bool = True
    tokens: Mapping[str, frozenset[str]] = field(default_factory=dict, repr=False)
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT
    cors_origins: list[str] | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ApiSettings:
        import os

        env = os.environ if environ is None else environ
        mode = env.get("RISKBOT_AUTH", "on").strip().lower()
        if mode not in ("on", "off"):
            raise ConfigError("RISKBOT_AUTH must be 'on' or 'off'")
        try:
            limit = int(env.get("RISKBOT_RATE_LIMIT", str(DEFAULT_RATE_LIMIT)))
        except ValueError:
            raise ConfigError("RISKBOT_RATE_LIMIT must be an integer") from None
        if limit < 0:
            raise ConfigError("RISKBOT_RATE_LIMIT must be >= 0")
        origins_raw = env.get("RISKBOT_CORS_ORIGINS")
        origins = None if origins_raw is None else [o.strip() for o in origins_raw.split(",") if o.strip()]
        return cls(
            auth_enabled=mode == "on",
            tokens=parse_tokens(env.get("RISKBOT_API_TOKENS", "")),
            rate_limit_per_minute=limit,
            cors_origins=origins,
        )


class RateLimiter:
    """In-memory sliding-window limiter keyed by an opaque string. Thread-safe; per process."""

    def __init__(self, limit: int, window: float = RATE_WINDOW_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> float | None:
        """Record a hit; return ``None`` if allowed, else seconds until a slot frees up."""
        if self.limit <= 0:
            return None
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(self.window - (now - q[0]), 0.0)
            q.append(now)
            return None


class Authenticator:
    """Builds the per-scope FastAPI dependencies for one app."""

    def __init__(self, settings: ApiSettings) -> None:
        self.settings = settings
        self.limiter = RateLimiter(settings.rate_limit_per_minute)

    def _identify(self, presented: str) -> frozenset[str] | None:
        """Constant-time lookup: compares against every configured token, never short-circuits."""
        found: frozenset[str] | None = None
        probe = presented.encode()
        for token, scopes in self.settings.tokens.items():
            if hmac.compare_digest(probe, token.encode()):
                found = scopes
        return found

    def require(self, scope: str) -> Callable[[Request], None]:
        assert scope in SCOPES

        def dependency(request: Request) -> None:
            if not self.settings.auth_enabled:
                return
            header = request.headers.get("authorization", "")
            kind, _, presented = header.partition(" ")
            presented = presented.strip()
            challenge = {"WWW-Authenticate": "Bearer"}
            if kind.lower() != "bearer" or not presented:
                raise ApiAuthError(401, "unauthorized", "missing bearer token", challenge)
            scopes = self._identify(presented)
            if scopes is None:
                raise ApiAuthError(401, "unauthorized", "invalid bearer token", challenge)
            retry = self.limiter.check(hashlib.sha256(presented.encode()).hexdigest())
            if retry is not None:
                wait = max(int(retry) + 1, 1)
                raise ApiAuthError(429, "rate_limited", "rate limit exceeded", {"Retry-After": str(wait)},
                                   {"retry_after_seconds": wait})
            if scope not in scopes:
                raise ApiAuthError(403, "forbidden", f"token lacks the '{scope}' scope", None,
                                   {"required_scope": scope})

        return dependency
