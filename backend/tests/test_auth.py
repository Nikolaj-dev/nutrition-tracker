"""Проверки cookie сессии и ограничения неудачных входов."""

from app.core.auth import LoginThrottle, credentials_match, issue_token, signing_key, token_valid

KEY = signing_key("", "me", "secret-pass")


def test_token_roundtrip():
    """Выданный токен проходит проверку."""
    token = issue_token(KEY, "me", 60, now=1000)
    assert token_valid(KEY, "me", token, now=1030)


def test_token_expires():
    """Просроченный токен больше не пускает."""
    token = issue_token(KEY, "me", 60, now=1000)
    assert not token_valid(KEY, "me", token, now=1061)


def test_token_rejects_other_key_and_user():
    """Токен чужого ключа или другого пользователя отклоняется."""
    token = issue_token(KEY, "me", 60, now=1000)
    assert not token_valid(signing_key("", "me", "new-pass"), "me", token, now=1010)
    assert not token_valid(KEY, "someone", token, now=1010)


def test_token_rejects_garbage():
    """Испорченный токен отклоняется."""
    assert not token_valid(KEY, "me", None)
    assert not token_valid(KEY, "me", "not-a-token")
    assert not token_valid(KEY, "me", "bWV8OTk5OTk5OTk5OXxmYWtl")


def test_credentials_match():
    """Верные логин и пароль принимаются, неверные нет."""
    assert credentials_match("me", "secret-pass", "me", "secret-pass")
    assert not credentials_match("me", "wrong", "me", "secret-pass")
    assert not credentials_match("you", "secret-pass", "me", "secret-pass")


def test_throttle_blocks_after_limit_and_recovers():
    """После лимита неудачных попыток вход закрывается и позже снова открывается."""
    throttle = LoginThrottle(max_failures=3, window_seconds=100)
    for second in range(3):
        assert throttle.retry_after("ip", now=second) == 0
        throttle.fail("ip", now=second)
    assert throttle.retry_after("ip", now=10) == 90
    assert throttle.retry_after("other", now=10) == 0
    assert throttle.retry_after("ip", now=103) == 0


def test_throttle_reset_on_success():
    """Удачный вход сбрасывает счётчик неудач."""
    throttle = LoginThrottle(max_failures=2, window_seconds=100)
    throttle.fail("ip", now=0)
    throttle.reset("ip")
    throttle.fail("ip", now=1)
    assert throttle.retry_after("ip", now=2) == 0
