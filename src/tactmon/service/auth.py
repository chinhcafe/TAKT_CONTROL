"""Manager (admin) authentication.

* Password stored as a salted scrypt hash (stdlib hashlib) in the `meta` table - never plaintext.
* First run: a documented default password exists and the account is flagged `must_change`;
  until the password is changed the session may only call change_password.
* 5 wrong attempts -> locked for 30 s (counter and lock live in memory; a restart clears them,
  which is acceptable for a local kiosk).
* A token expires after `idle_s` (default 120 s) without use. The backend checks the token on
  every admin call - hiding buttons in the UI is not security.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading

from ..config import Settings
from ..core.clock import Clock
from ..core.models import TactError
from ..storage.repository import Repository

DEFAULT_PASSWORD = "admin"
MIN_PASSWORD_LEN = 6
_N, _R, _P = 2**14, 8, 1
_KEY_HASH = "admin_password_hash"
_KEY_MUST_CHANGE = "admin_must_change"


class AuthError(TactError):
    code = "auth_error"


class InvalidPassword(AuthError):
    code = "invalid_password"

    def __init__(self, attempts_left: int) -> None:
        super().__init__(f"invalid password ({attempts_left} attempts left)")
        self.attempts_left = attempts_left


class Locked(AuthError):
    code = "locked"

    def __init__(self, retry_after_s: float) -> None:
        super().__init__(f"too many attempts; retry in {retry_after_s:.0f}s")
        self.retry_after_s = retry_after_s


class TokenInvalid(AuthError):
    code = "token_invalid"  # missing, unknown or expired


class PasswordChangeRequired(AuthError):
    code = "password_change_required"


class WeakPassword(AuthError):
    code = "weak_password"


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(
        _N.bit_length() - 1, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(digest).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, log_n, r, p, salt_b64, hash_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(hash_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"), salt=base64.b64decode(salt_b64),
            n=2 ** int(log_n), r=int(r), p=int(p), dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def check_new_password(new: str, old: str | None = None) -> None:
    if len(new) < MIN_PASSWORD_LEN or new == DEFAULT_PASSWORD or new == old:
        raise WeakPassword(f"at least {MIN_PASSWORD_LEN} characters, different from the old and default password")


def set_station_password(repo: Repository, old: str, new: str) -> None:
    """Offline change (admin tool, run on the machine): the current password is always required."""
    if not verify_password(old, repo.get_meta(_KEY_HASH) or ""):
        raise InvalidPassword(0)
    check_new_password(new, old)
    with repo.transaction():
        repo.set_meta(_KEY_HASH, hash_password(new))
        repo.set_meta(_KEY_MUST_CHANGE, "0")


def reset_station_password(repo: Repository) -> None:
    """Forgotten password: back to the default, which must be changed at the next login."""
    with repo.transaction():
        repo.set_meta(_KEY_HASH, hash_password(DEFAULT_PASSWORD))
        repo.set_meta(_KEY_MUST_CHANGE, "1")


class AdminAuth:
    def __init__(self, repo: Repository, clock: Clock, settings: Settings) -> None:
        self._repo = repo
        self._clock = clock
        self._s = settings
        self._lock = threading.RLock()
        self._tokens: dict[str, float] = {}  # token -> mono time of last use
        self._failures = 0
        self._locked_until = 0.0
        if self._repo.get_meta(_KEY_HASH) is None:
            self._repo.set_meta(_KEY_HASH, hash_password(DEFAULT_PASSWORD))
            self._repo.set_meta(_KEY_MUST_CHANGE, "1")

    # ----------------------------------------------------------------- state --
    @property
    def must_change(self) -> bool:
        return self._repo.get_meta(_KEY_MUST_CHANGE) == "1"

    def _mono(self) -> float:
        return self._clock.now().mono

    # ----------------------------------------------------------------- login --
    def login(self, password: str) -> dict:
        with self._lock:
            now = self._mono()
            if now < self._locked_until:
                raise Locked(self._locked_until - now)
            stored = self._repo.get_meta(_KEY_HASH) or ""
            if not verify_password(password, stored):
                self._failures += 1
                if self._failures >= self._s.admin_max_attempts:
                    self._failures = 0
                    self._locked_until = now + self._s.admin_lock_s
                    raise Locked(self._s.admin_lock_s)
                raise InvalidPassword(self._s.admin_max_attempts - self._failures)
            self._failures = 0
            token = secrets.token_urlsafe(24)
            self._tokens[token] = now
            return {"token": token, "must_change": self.must_change, "idle_s": self._s.admin_idle_s}

    def logout(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(token, None)

    def check(self, token: str | None, allow_change_only: bool = False) -> None:
        """Validate (and refresh) a token. Raises TokenInvalid / PasswordChangeRequired."""
        with self._lock:
            now = self._mono()
            for t in [t for t, last in self._tokens.items() if now - last > self._s.admin_idle_s]:
                del self._tokens[t]  # sweep expired tokens
            if not token or token not in self._tokens:
                raise TokenInvalid("login required")
            self._tokens[token] = now  # inactivity timer restarts on every use
            if self.must_change and not allow_change_only:
                raise PasswordChangeRequired("change the default password first")

    # ---------------------------------------------------------------- change --
    def change_password(self, token: str | None, old: str, new: str) -> None:
        with self._lock:
            self.check(token, allow_change_only=True)
            if not verify_password(old, self._repo.get_meta(_KEY_HASH) or ""):
                raise InvalidPassword(self._s.admin_max_attempts)
            check_new_password(new, old)
            with self._repo.transaction():
                self._repo.set_meta(_KEY_HASH, hash_password(new))
                self._repo.set_meta(_KEY_MUST_CHANGE, "0")
