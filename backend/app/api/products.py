"""Каталог продуктов: список, картинки, переименование и объединение карточек."""

import base64
import binascii
import hashlib
from datetime import timedelta
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import now_tz, today_in_zone
from app.db.models import NutritionEntry, Product
from app.db.session import MainSessionLocal, get_session
from app.services import catalog, meal_plan
from app.services.catalog import name_key
from app.services.frequent import frequent_foods
from app.services.product_images import finder, sniff
from app.services.repository import all_dishes

router = APIRouter()

MAX_BYTES = 2_000_000
MAX_UPLOAD_BASE64 = MAX_BYTES * 4 // 3 + 4


class ProductImageIn(BaseModel):
    """Своё фото продукта: тип файла и содержимое в base64."""

    model_config = ConfigDict(extra="forbid")

    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    data: str = Field(min_length=1, max_length=MAX_UPLOAD_BASE64)


class ProductMerge(BaseModel):
    """Какие карточки влить в одну: цель и источники."""

    model_config = ConfigDict(extra="forbid")

    target_id: int
    source_ids: list[int] = Field(min_length=1, max_length=50)


class ProductRename(BaseModel):
    """Новое название карточки продукта."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=300)


def mirror_of(request: Request):
    """Служба зеркал: после правки каталога обновляет бэкап продуктов и фото."""
    return request.app.state.mirror


async def main_product(session: AsyncSession, name: str) -> Product:
    """Карточка из основного каталога. Фото и поиск картинок всегда идут туда, даже в тестовом режиме."""
    product = await catalog.find_product(session, name)
    if product is None:
        raise HTTPException(status_code=404, detail="Продукта нет в основном каталоге")
    return product


@router.get("/products/from-journal")
async def journal_products(
    days: Annotated[int, Query(ge=1, le=365)] = 90,
    limit: Annotated[int, Query(ge=1, le=200)] = 60,
    session: AsyncSession = Depends(get_session),
):
    """Продукты из журнала и продукты из файла плана. Блюда меню в список не попадают."""
    since = today_in_zone() - timedelta(days=days - 1)
    entries = await session.scalars(
        select(NutritionEntry).where(NutritionEntry.consumed_date >= since).order_by(NutritionEntry.recorded_at.desc())
    )
    dishes = list(await all_dishes(session)) + [SimpleNamespace(name=dish["name"]) for dish in await meal_plan.visible_dishes(session)]
    items = frequent_foods(entries, dishes, limit)
    seen = {item["key"] for item in items}
    dish_names = {name_key(dish.name) for dish in dishes}
    for product in meal_plan.products():
        if product["key"] in seen or product["key"] in dish_names:
            continue
        items.append(product)
    return {"items": items}


@router.get("/products")
async def list_products(session: AsyncSession = Depends(get_session)):
    """Каталог для экрана продуктов: сколько раз продукт ели и когда в последний раз."""
    usage_count = func.count(NutritionEntry.id)
    rows = await session.execute(
        select(Product, usage_count, func.max(NutritionEntry.consumed_date))
        .outerjoin(NutritionEntry, NutritionEntry.item_name == Product.name)
        .group_by(Product.id)
        .order_by(usage_count.desc(), Product.name)
    )
    return {
        "products": [
            {
                "id": product.id,
                "name": product.name,
                "entry_type": product.entry_type,
                "aliases": product.aliases,
                "image_source": product.image_source,
                "image_ref": product.image_ref,
                "uses": uses,
                "last_date": last_date.isoformat() if last_date else None,
            }
            for product, uses, last_date in rows
        ]
    }


@router.get("/products/image")
async def product_image(request: Request, name: str = Query(min_length=1, max_length=300)):
    """Отдаёт фото или иконку продукта. Повторный запрос с тем же ETag получает 304."""
    # Photos live in the real catalogue only; dev mode shows the same pictures.
    async with MainSessionLocal() as session:
        product = await catalog.find_product(session, name)
        data, mime_type = None, ""
        if product is not None and product.image_source in catalog.PHOTO_SOURCES:
            await session.refresh(product, ["image"])
            data, mime_type = product.image, product.image_type
    if not data:
        return Response(status_code=404, headers={"Cache-Control": "private, max-age=300"})
    etag = f'"{hashlib.sha1(data).hexdigest()[:16]}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=86400", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=data, media_type=mime_type, headers=headers)


@router.put("/products/image")
async def upload_product_image(body: ProductImageIn, request: Request, name: str = Query(min_length=1, max_length=300)):
    """Ставит своё фото на карточку и отправляет его в бэкап."""
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Фото повреждено") from exc
    mime_type = sniff(data)
    if mime_type is None or len(data) > MAX_BYTES:
        raise HTTPException(status_code=422, detail="Нужна картинка JPEG, PNG или WEBP до 2 МБ")
    async with MainSessionLocal() as session:
        product = await main_product(session, name)
        product.image, product.image_type, product.image_source = data, mime_type, "user"
        product.image_checked_at = now_tz()
        await session.commit()
    await mirror_of(request).push_dates([], photos=True)
    return {"image_source": "user"}


@router.delete("/products/image", status_code=204)
async def delete_product_image(request: Request, name: str = Query(min_length=1, max_length=300)):
    """Убирает картинку и запрещает подбирать её заново, пока пользователь сам не попросит."""
    async with MainSessionLocal() as session:
        product = await main_product(session, name)
        had_photo = product.image_source == "user"
        product.image, product.image_type, product.image_source = None, "", "removed"
        product.image_checked_at = now_tz()
        await session.commit()
    if had_photo:
        await mirror_of(request).push_dates([], photos=True)
    return Response(status_code=204)


@router.post("/products/image/search")
async def search_product_image(name: str = Query(min_length=1, max_length=300)):
    """Заново подбирает иконку. Своё фото не трогает: его сначала нужно удалить."""
    async with MainSessionLocal() as session:
        product = await main_product(session, name)
        if product.image_source == "user":
            raise HTTPException(status_code=409, detail="У продукта ваше фото — сначала удалите его")
        product.image, product.image_type, product.image_source, product.image_ref = None, "", "", ""
        product.image_checked_at = None  # so the background retry picks the card up if this attempt is cut short
        await session.commit()
        target = (product.id, product.name, product.entry_type, "")
    found = await finder.search([target])
    return {"found": bool(found)}


@router.post("/products/merge")
async def merge_products(body: ProductMerge, request: Request, session: AsyncSession = Depends(get_session)):
    """Объединяет несколько карточек в одну и переименовывает записи журнала."""
    target = await session.get(Product, body.target_id)
    sources = list(await session.scalars(select(Product).where(Product.id.in_(body.source_ids))))
    if target is None or len(sources) != len(set(body.source_ids)):
        raise HTTPException(status_code=404, detail="Продукт не найден")
    try:
        days = await catalog.merge(session, target, sources)
    except catalog.CatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session.commit()
    await mirror_of(request).push_dates(days, photos=True)
    return {"name": target.name, "merged": len(sources), "days": len(days)}


@router.patch("/products/{product_id}")
async def rename_product(product_id: int, body: ProductRename, request: Request, session: AsyncSession = Depends(get_session)):
    """Переименовывает продукт в каталоге и во всех записях журнала."""
    product = await session.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Продукт не найден")
    try:
        days = await catalog.rename(session, product, body.name)
    except catalog.CatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session.commit()
    await mirror_of(request).push_dates(days, photos=True)
    return {"name": product.name, "days": len(days)}
