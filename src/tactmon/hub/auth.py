"""Hub accounts: one `admin` (all lines) and any number of leaders, each assigned to one or more lines.

Same rules as the station's manager password: scrypt hashes, forced change of the default password,
5 wrong attempts lock the account for 30 s, tokens expire after `admin_idle_s` without use.
Permission is checked on the server for every call.
"""

from __future__ import annotations

import secrets
import threading

from ..config import Settings
from ..core.clock import Clock
from ..service.auth import (
    AuthError,
    InvalidPassword,
    Locked,
    MIN_PASSWORD_LEN,
    PasswordChangeRequired,
    TokenInvalid,
    WeakPassword,
    verify_password,
)
from .store import DEFAULT_PASSWORD, HubStore


class Forbidden(AuthError):
    code = "forbidden"  # valid login, but not allowed to touch this line / action


class HubAuth:
    def __init__(self, store: HubStore, clock: Clock, settings: Settings) -> None:
        self.store, self._clock, self._s = store, clock, settings
        self._lock = threading.RLock()
        self._tokens: dict[str, dict] = {}
        self._fails: dict[str, int] = {}
        self._locked: dict[str, float] = {}
        store.ensure_default_admin()

    def _mono(self) -> float:
        return self._clock.now().mono

    def login(self, username: str, password: str) -> dict:
        with self._lock:
            now = self._mono()
            if now < self._locked.get(username, 0):
                raise Locked(self._locked[username] - now)
            user = self.store.get_user(username)
            if user is None or not verify_password(password, user["password_hash"]):
                self._fails[username] = self._fails.get(username, 0) + 1
                if self._fails[username] >= self._s.admin_max_attempts:
                    self._fails[username] = 0
                    self._locked[username] = now + self._s.admin_lock_s
                    raise Locked(self._s.admin_lock_s)
                raise InvalidPassword(self._s.admin_max_attempts - self._fails[username])
            self._fails[username] = 0
            token = secrets.token_urlsafe(24)
            self._tokens[token] = {"username": username, "role": user["role"], "last": now}
            return {"token": token, "username": username, "role": user["role"],
                    "display_name": user["display_name"], "must_change": bool(user["must_change"]),
                    "lines": self.store.user_lines(username), "idle_s": self._s.admin_idle_s}

    def logout(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(token, None)

    def check(self, token: str | None, line_id: str | None = None, admin_only: bool = False,
              allow_change_only: bool = False) -> dict:
        """Validate (and refresh) a token; enforce role and line scope. Returns {username, role}."""
        with self._lock:
            now = self._mono()
            for t in [t for t, v in self._tokens.items() if now - v["last"] > self._s.admin_idle_s]:
                del self._tokens[t]
            if not token or token not in self._tokens:
                raise TokenInvalid("login required")
            info = self._tokens[token]
            info["last"] = now
            user = self.store.get_user(info["username"])
            if user is None:
                raise TokenInvalid("account disabled")
            if user["must_change"] and not allow_change_only:
                raise PasswordChangeRequired("change the default password first")
            role = user["role"]
            if admin_only and role != "admin":
                raise Forbidden("this action needs the hub administrator")
            if line_id is not None and role != "admin" and line_id not in self.store.user_lines(info["username"]):
                raise Forbidden(f"no access to line {line_id!r}")
            return {"username": info["username"], "role": role}

    def visible_lines(self, who: dict) -> list[str] | None:
        """None = all lines (admin)."""
        return None if who["role"] == "admin" else self.store.user_lines(who["username"])

    def change_password(self, token: str | None, old: str, new: str) -> None:
        with self._lock:
            who = self.check(token, allow_change_only=True)
            user = self.store.get_user(who["username"])
            if not verify_password(old, user["password_hash"]):
                raise InvalidPassword(self._s.admin_max_attempts)
            if len(new) < MIN_PASSWORD_LEN or new == DEFAULT_PASSWORD or new == old:
                raise WeakPassword(f"at least {MIN_PASSWORD_LEN} characters, different from the old and default password")
            self.store.set_password(who["username"], new)
