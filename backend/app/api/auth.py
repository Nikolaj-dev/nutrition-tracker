"""Вход, выход и проверка сессии. Эти пути открыты без cookie."""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import COOKIE_NAME, LoginThrottle, credentials_match, issue_token, signing_key, token_valid
from app.core.config import get_settings
from app.services.applog import log_event

router = APIRouter(prefix="/auth")
throttle = LoginThrottle()

PUBLIC_PATHS = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}


class LoginIn(BaseModel):
    """Логин и пароль из формы входа."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(max_length=200)
    password: str = Field(max_length=500)


def auth_enabled() -> bool:
    """Вход включён, только если в настройках задан пароль."""
    return bool(get_settings().auth_password)


def session_key() -> bytes:
    """Ключ подписи текущей сессии."""
    settings = get_settings()
    return signing_key(settings.auth_secret, settings.auth_username, settings.auth_password)


def is_authenticated(request: Request) -> bool:
    """Есть ли у запроса действующая cookie. Если пароль пуст, вход не требуется."""
    if not auth_enabled():
        return True
    return token_valid(session_key(), get_settings().auth_username, request.cookies.get(COOKIE_NAME))


def client_ip(request: Request) -> str:
    """Адрес клиента для ограничения попыток. За Caddy берётся X-Real-IP."""
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


@router.get("/me")
async def me(request: Request):
    """Показывает, нужен ли вход и вошёл ли уже этот браузер."""
    return {"enabled": auth_enabled(), "authenticated": is_authenticated(request)}


@router.post("/login")
async def login(payload: LoginIn, request: Request, response: Response):
    """Проверяет пароль и ставит cookie сессии."""
    settings = get_settings()
    if not auth_enabled():
        return {"enabled": False, "authenticated": True}
    client = client_ip(request)
    wait = throttle.retry_after(client)
    agent = request.headers.get("user-agent", "")[:200]
    if wait:
        log_event("app", "warning", "Вход заблокирован: слишком много попыток", f"IP {client}", {"IP": client, "Разблокировка через, с": wait, "Браузер": agent})
        raise HTTPException(429, f"Слишком много попыток. Повторите через {max(1, wait // 60)} мин.", headers={"Retry-After": str(wait)})
    if not credentials_match(payload.username.strip(), payload.password, settings.auth_username, settings.auth_password):
        throttle.fail(client)
        log_event("app", "warning", "Неудачная попытка входа", f"IP {client}", {"IP": client, "Логин": payload.username.strip()[:60], "Браузер": agent})
        raise HTTPException(401, "Неверный логин или пароль")
    throttle.reset(client)
    log_event("app", "info", "Вход выполнен", f"IP {client}", {"IP": client, "Браузер": agent})
    ttl = settings.auth_session_days * 86_400
    response.set_cookie(
        COOKIE_NAME,
        issue_token(session_key(), settings.auth_username, ttl),
        max_age=ttl,
        httponly=True,
        samesite="strict",
        secure=settings.auth_cookie_secure,
        path="/",
    )
    return {"enabled": True, "authenticated": True}


@router.post("/logout")
async def logout(response: Response):
    """Удаляет cookie сессии."""
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"enabled": auth_enabled(), "authenticated": False}
