"""Human web sessions for the local API (the web UI is a HUMAN approval channel).

`python -m cpath.cli serve` generates a ONE-TIME login token and prints it to the terminal of the person who
started the server. Only its SHA-256 is kept (in this process's memory). POST /api/session {token} exchanges it
(once) for a session: a random session id in an HttpOnly, SameSite=Strict cookie, plus a CSRF token returned in
the response body that the page must echo in the X-CSRF header of every state-changing human request. Session
ids are also stored hashed. Nothing here is persisted, logged, or returned by any endpoint except the CSRF
token to the browser that just logged in. Restarting the server invalidates every session.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

COOKIE = "cp_human_session"
CSRF_HEADER = "X-CSRF"
SESSION_TTL_S = 8 * 3600


def _h(x: str) -> str:
    return hashlib.sha256(x.encode("utf-8")).hexdigest()


def new_login_token() -> str:
    return secrets.token_urlsafe(24)


@dataclass
class HumanSessions:
    login_token_hash: Optional[str] = None  # sha256 of the one-time login token; None once used
    issued: bool = False  # this server issued a human login token at start (stays true after it is used)
    ttl_s: int = SESSION_TTL_S
    _sessions: dict[str, dict] = field(default_factory=dict)  # sha256(session id) -> {csrf_hash, expires}
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def with_token(cls, token: Optional[str]) -> "HumanSessions":
        return cls(login_token_hash=_h(token) if token else None, issued=bool(token))

    @property
    def login_available(self) -> bool:
        """The one-time token has not been used yet."""
        return self.login_token_hash is not None

    @property
    def login_token_consumed(self) -> bool:
        return self.issued and self.login_token_hash is None

    def login(self, token: str) -> Optional[tuple[str, str, float]]:
        """One-time token -> (session id, csrf token, expires_at epoch s); None if wrong or already used."""
        with self._lock:
            if not self.login_token_hash or not token:
                return None
            if not hmac.compare_digest(_h(token), self.login_token_hash):
                return None
            self.login_token_hash = None  # one time
            sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            exp = time.time() + self.ttl_s
            self._sessions[_h(sid)] = {"csrf_hash": _h(csrf), "expires": exp}
            return sid, csrf, exp

    def check(self, sid: Optional[str], csrf: Optional[str]) -> str:
        """'ok' | 'no_session' | 'bad_csrf'."""
        with self._lock:
            rec = self._sessions.get(_h(sid)) if sid else None
            if rec is None or rec["expires"] < time.time():
                return "no_session"
            if not csrf or not hmac.compare_digest(_h(csrf), rec["csrf_hash"]):
                return "bad_csrf"
            return "ok"

    def active(self, sid: Optional[str]) -> bool:
        with self._lock:
            rec = self._sessions.get(_h(sid)) if sid else None
            return bool(rec and rec["expires"] >= time.time())

    def logout(self, sid: Optional[str]) -> bool:
        with self._lock:
            return self._sessions.pop(_h(sid), None) is not None if sid else False
