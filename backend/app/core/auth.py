import base64
import hashlib
import hmac
import time
from collections import deque

COOKIE_NAME = "nt_session"
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60


def signing_key(secret: str, username: str, password: str) -> bytes:
    # Without an explicit secret the key follows the credentials, so changing the password logs out every session.
    material = secret or f"{username}\0{password}"
    return hashlib.sha256(b"nutrition-session\0" + material.encode()).digest()


def _sign(key: bytes, payload: str) -> str:
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def issue_token(key: bytes, username: str, ttl_seconds: int, now: float | None = None) -> str:
    expires = int((time.time() if now is None else now) + ttl_seconds)
    payload = f"{username}|{expires}"
    return base64.urlsafe_b64encode(f"{payload}|{_sign(key, payload)}".encode()).decode()


def token_valid(key: bytes, username: str, token: str | None, now: float | None = None) -> bool:
    if not token:
        return False
    try:
        name, expires, signature = base64.urlsafe_b64decode(token.encode()).decode().rsplit("|", 2)
        expires_at = int(expires)
    except (ValueError, UnicodeDecodeError):
        return False
    if not hmac.compare_digest(signature, _sign(key, f"{name}|{expires}")):
        return False
    return name == username and expires_at > (time.time() if now is None else now)


def credentials_match(username: str, password: str, expected_username: str, expected_password: str) -> bool:
    user_ok = hmac.compare_digest(username.encode(), expected_username.encode())
    pass_ok = hmac.compare_digest(password.encode(), expected_password.encode())
    return user_ok and pass_ok


class LoginThrottle:
    def __init__(self, max_failures: int = MAX_FAILURES, window_seconds: int = FAILURE_WINDOW_SECONDS):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}

    def _recent(self, client: str, now: float) -> deque[float]:
        attempts = self._failures.setdefault(client, deque())
        while attempts and attempts[0] <= now - self.window_seconds:
            attempts.popleft()
        return attempts

    def retry_after(self, client: str, now: float | None = None) -> int:
        current = time.time() if now is None else now
        attempts = self._recent(client, current)
        if len(attempts) < self.max_failures:
            return 0
        return max(1, int(attempts[0] + self.window_seconds - current))

    def fail(self, client: str, now: float | None = None) -> None:
        current = time.time() if now is None else now
        self._recent(client, current).append(current)

    def reset(self, client: str) -> None:
        self._failures.pop(client, None)
