"""Вход одного пользователя: подпись cookie сессии и ограничение неудачных попыток."""

import base64
import hashlib
import hmac
import time
from collections import deque

COOKIE_NAME = "nt_session"
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60


def signing_key(secret: str, username: str, password: str) -> bytes:
    """Ключ подписи сессии. Без AUTH_SECRET ключ зависит от пароля, поэтому смена пароля закрывает все сессии."""
    material = secret or f"{username}\0{password}"
    return hashlib.sha256(b"nutrition-session\0" + material.encode()).digest()


def _sign(key: bytes, payload: str) -> str:
    """Подпись содержимого cookie, чтобы его нельзя было подменить."""
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def issue_token(key: bytes, username: str, ttl_seconds: int, now: float | None = None) -> str:
    """Выпускает cookie сессии со сроком жизни."""
    expires = int((time.time() if now is None else now) + ttl_seconds)
    payload = f"{username}|{expires}"
    return base64.urlsafe_b64encode(f"{payload}|{_sign(key, payload)}".encode()).decode()


def token_valid(key: bytes, username: str, token: str | None, now: float | None = None) -> bool:
    """Проверяет подпись, логин и срок cookie. Нужна middleware перед каждым запросом API."""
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
    """Сверяет логин и пароль без утечки времени сравнения."""
    user_ok = hmac.compare_digest(username.encode(), expected_username.encode())
    pass_ok = hmac.compare_digest(password.encode(), expected_password.encode())
    return user_ok and pass_ok


class LoginThrottle:
    """Считает неудачные входы с одного адреса и временно закрывает вход."""

    def __init__(self, max_failures: int = MAX_FAILURES, window_seconds: int = FAILURE_WINDOW_SECONDS):
        """Готовит счётчик неудачных входов. Срок блокировки задаётся при создании."""
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}

    def _recent(self, client: str, now: float) -> deque[float]:
        """Неудачные попытки этого адреса внутри окна."""
        attempts = self._failures.setdefault(client, deque())
        while attempts and attempts[0] <= now - self.window_seconds:
            attempts.popleft()
        return attempts

    def retry_after(self, client: str, now: float | None = None) -> int:
        """Сколько секунд ещё нельзя входить. Ноль — вход открыт."""
        current = time.time() if now is None else now
        attempts = self._recent(client, current)
        if len(attempts) < self.max_failures:
            return 0
        return max(1, int(attempts[0] + self.window_seconds - current))

    def fail(self, client: str, now: float | None = None) -> None:
        """Запоминает неудачную попытку."""
        current = time.time() if now is None else now
        self._recent(client, current).append(current)

    def reset(self, client: str) -> None:
        """Сбрасывает счётчик после успешного входа."""
        self._failures.pop(client, None)
