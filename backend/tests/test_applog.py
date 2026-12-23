"""Проверки журнала прокси: чья ошибка и как делится время ответа."""

import httpx

from app.db.models import AppLog
from app.services import gemini
from app.services.applog import details_of


def capture(monkeypatch) -> list[tuple]:
    """Перехватывает события журнала вместо записи в базу."""
    events: list[tuple] = []
    monkeypatch.setattr(gemini, "log_event", lambda *args, **kwargs: events.append(args))
    return events


def proxy_response(status: int, body: dict, headers: dict | None = None) -> httpx.Response:
    """Собирает ответ прокси с нужным статусом и заголовками."""
    return httpx.Response(status, json=body, headers=headers or {}, request=httpx.Request("POST", "https://proxy.test/api/proxy"))


def test_gemini_refusal_is_not_a_proxy_error(monkeypatch):
    """Отказ Gemini после доставки не считается сбоем прокси."""
    events = capture(monkeypatch)
    gemini.log_proxy(proxy_response(400, {"error": {"code": 400, "message": "Unable to process input image"}}), 650, "generateContent", 5000)

    source, level, title = events[0][:3]
    assert (source, level) == ("proxy", "info")
    assert "Gemini ответил 400" in title


def test_proxy_own_failure_is_an_error(monkeypatch):
    """Сбой самого прокси пишется как ошибка прокси."""
    events = capture(monkeypatch)
    gemini.log_proxy(proxy_response(401, {"error": "unauthorized"}), 80, "generateContent", 100)
    gemini.log_proxy(proxy_response(502, {"error": "Gemini is unreachable: ETIMEDOUT"}), 9000, "generateContent", 100)

    assert [event[1] for event in events] == ["error", "error"]
    assert dict(events[0][4])["Чья ошибка"] == "прокси"


def test_proxy_timing_split(monkeypatch):
    """Время ответа делится на Gemini и на прокси с сетью."""
    events = capture(monkeypatch)
    headers = {"x-proxy-upstream-ms": "900", "x-proxy-region": "fra1", "x-vercel-id": "arn1::fra1::abc"}
    gemini.log_proxy(proxy_response(200, {"candidates": []}, headers), 1200, "generateContent", 2048)

    details = events[0][4]
    assert details["Регион функции"] == "fra1"
    assert details["Из них Gemini, мс"] == 900 and details["Прокси и сеть, мс"] == 300
    assert details["Отправлено, КБ"] == 2.0


def test_details_keep_their_order():
    """Подробности события сохраняют порядок полей."""
    row = AppLog(details=[["Сообщение", "кофе"], ["Фото", "нет"], ["Модель", "x"]])
    assert list(details_of(row)) == ["Сообщение", "Фото", "Модель"]
