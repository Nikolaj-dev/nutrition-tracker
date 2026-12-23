"""Чат с Gemini: сообщение или фото превращается в записи журнала."""

from datetime import date as Date
from datetime import datetime, time
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.router import build_dashboard, create_entry_row, mirror_of
from app.core.timeutil import ZONE, iso_seconds, now_tz, today_in_zone
from app.db.models import ChatMessage
from app.db.session import get_session
from app.services import catalog, gemini, meal_plan
from app.services.catalog import name_key
from app.services.repository import all_dishes

router = APIRouter()

# Vercel rejects request bodies over 4.5 MB, and the photo travels through the proxy.
MAX_IMAGE_BASE64 = 4_000_000


class ChatImageIn(BaseModel):
    """Фото в запросе чата: тип и содержимое в base64."""

    model_config = ConfigDict(extra="forbid")

    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    data: str = Field(min_length=1, max_length=MAX_IMAGE_BASE64)


class ChatIn(BaseModel):
    """Одно сообщение чата: текст, день и необязательное фото."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=2000)
    date: Date | None = None
    image: ChatImageIn | None = None


def message_payload(row: ChatMessage) -> dict:
    """Одно сообщение переписки для экрана чата, вместе с тем, что бот записал."""
    return {
        "id": row.id,
        "role": row.role,
        "text": row.text,
        "has_photo": row.has_photo,
        "date": row.consumed_date.isoformat(),
        "items": row.items or [],
        "created_at": iso_seconds(row.created_at),
    }


@router.get("/chat")
async def chat_history(limit: Annotated[int, Query(ge=1, le=300)] = 80, session: AsyncSession = Depends(get_session)):
    """Последние сообщения чата и признак, настроен ли Gemini."""
    rows = list(await session.scalars(select(ChatMessage).order_by(ChatMessage.id.desc()).limit(limit)))
    return {"configured": gemini.configured(), "messages": [message_payload(row) for row in reversed(rows)]}


@router.post("/chat")
async def chat_send(body: ChatIn, request: Request, session: AsyncSession = Depends(get_session)):
    """Отправляет сообщение в Gemini, сохраняет разобранную еду и возвращает обе реплики."""
    text = " ".join(body.text.split())
    if not text and body.image is None:
        raise HTTPException(status_code=422, detail="Напишите сообщение или приложите фото")
    image = gemini.ChatImage(body.image.mime_type, body.image.data) if body.image else None
    try:
        user, bot = await run_chat(session, text, image, body.date or today_in_zone())
    except gemini.GeminiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if bot.items:
        await mirror_of(request).push_dates([bot.consumed_date])
    return {"messages": [message_payload(user), message_payload(bot)], "added": len(bot.items)}


async def run_chat(session: AsyncSession, text: str, image: gemini.ChatImage | None, day: Date) -> tuple[ChatMessage, ChatMessage]:
    """Один ход чата для веба и Telegram: Gemini разбирает сообщение, записи сохраняются, обе реплики пишутся в историю."""
    now = now_tz()
    fallback_time = now if day == now.date() else datetime.combine(day, time(12, 0), tzinfo=ZONE)

    recent = list(await session.scalars(select(ChatMessage).order_by(ChatMessage.id.desc()).limit(gemini.HISTORY_LIMIT)))
    history = [(row.role, row.text) for row in reversed(recent)]
    dashboard = await build_dashboard(session, day)
    eaten_today = {key: dashboard[key] for key in ("protein", "fat", "carbs", "fiber", "liquid_ml")} | {"calories": dashboard["eaten_calories"]}
    dishes = list(await all_dishes(session)) + [SimpleNamespace(**dish) for dish in await meal_plan.visible_dishes(session)]
    note = gemini.context_note(day, now, dashboard["targets"], eaten_today) + "\n" + gemini.menu_note(dishes)
    references = [
        gemini.Reference(row.name, row.grams_est, row.calories, row.calories_dev, row.protein, row.fat, row.carbs, row.fiber, row.water_ml)
        for row in dishes
        if row.grams_est > 0
    ]
    catalog_names = await catalog.names(session)
    seen = {name_key(name) for name in catalog_names}
    for product in meal_plan.products():
        if product["key"] not in seen:
            catalog_names.append(product["name"])
            seen.add(product["key"])

    analysis = await gemini.analyze(text, image, history, note, day, fallback_time, references, catalog_names[:200])

    items = []
    for entry, source in zip(analysis.entries, analysis.sources):
        raw = await create_entry_row(session, entry)
        items.append({**{key: raw[key] for key in ("id", "entry_type", "item_name", "amount_text", "calories", "calories_dev")}, "source": source})

    voice = image is not None and image.mime_type.startswith("audio/")
    user = ChatMessage(role="user", text=text or ("🎤 Голосовое сообщение" if voice else ""), has_photo=image is not None and not voice, consumed_date=day, items=[], created_at=now)
    bot = ChatMessage(role="bot", text=analysis.reply, has_photo=False, consumed_date=day, items=items, created_at=now_tz())
    session.add_all([user, bot])
    await session.commit()
    return user, bot


@router.delete("/chat", status_code=204)
async def chat_clear(session: AsyncSession = Depends(get_session)):
    """Стирает переписку. Записи журнала, которые чат уже создал, остаются."""
    await session.execute(delete(ChatMessage))
    await session.commit()
    return Response(status_code=204)
