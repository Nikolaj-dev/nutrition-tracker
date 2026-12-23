"""Картинки каталога: своё фото пользователя или подобранная иконка Iconify."""

import asyncio
import contextlib
import re
import time
from datetime import timedelta

import httpx
from sqlalchemy import or_, select

from app.core.timeutil import now_tz
from app.db.models import Product
from app.db.session import MainSessionLocal
from app.services import catalog, gemini
from app.services.applog import error_details, log_event

# Two flat 2D colored sets from Iconify that look alike: Iconito Food (a food-only set with oil, oats, sausage,
# stew...) and Google Noto Emoji (its Food & Drink section plus salt, droplet and other non-food emoji).
ICONIFY = "https://api.iconify.design"
ICON_SETS = {"iconito": None, "noto": "Food & Drink"}
ICON_URL = ICONIFY + "/{set}/{name}.svg?width=512&height=512"
POOL_TTL_SECONDS = 24 * 3600
SEARCH_LIMIT = 32
FOUND_LIMIT = 8
FALLBACK = {"food": "noto:fork-and-knife-with-plate", "drink": "noto:cup-with-straw"}
ICON_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_BYTES = 200_000
BATCH = 40
RETRY_AFTER = timedelta(days=1)
IDLE_SECONDS = 3600
RETRY_SOON_SECONDS = 300
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp", b"GIF8": "image/gif"}


class IconifyUnavailable(Exception):
    """Iconify не ответил: продукты остаются без поиска, повтор будет в следующем цикле."""


def sniff(data: bytes) -> str | None:
    """Определяет тип картинки по первым байтам. Нужна загрузке своего фото, расширение файла ненадёжно."""
    for magic, mime_type in IMAGE_TYPES.items():
        if data.startswith(magic):
            if mime_type == "image/webp" and data[8:12] != b"WEBP":
                return None
            return mime_type
    return None


def known_icon(ref: str) -> str:
    """Возвращает ссылку на иконку, если она из наших наборов, иначе пустую строку."""
    prefix, _, name = (ref or "").partition(":")
    return f"{prefix}:{name}" if prefix in ICON_SETS and ICON_NAME.match(name) else ""


def parse_collection(body, prefix: str) -> list[str]:
    """Иконки еды набора: из указанной категории или из всего набора, если категорий нет."""
    if not isinstance(body, dict):
        return []
    category = ICON_SETS[prefix]
    if category:
        icons = (body.get("categories") or {}).get(category) or []
    else:
        icons = list(body.get("uncategorized") or []) + [icon for group in (body.get("categories") or {}).values() for icon in group]
    refs = []
    for icon in icons:
        ref = known_icon(f"{prefix}:{icon}") if isinstance(icon, str) else ""
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def parse_search(body) -> list[str]:
    """Оставляет из ответа поиска только иконки наших наборов."""
    found = []
    for full in (body.get("icons") if isinstance(body, dict) else None) or []:
        ref = known_icon(str(full))
        if ref and ref not in found:
            found.append(ref)
    return found


class Iconify:
    """Клиент Iconify: список иконок еды, поиск и скачивание SVG."""

    _pool: list[str] = []
    _pool_at = 0.0

    def __init__(self, client: httpx.AsyncClient) -> None:
        """Работает через уже открытый HTTP-клиент одного цикла подбора."""
        self.client = client

    async def _json(self, path: str, params: dict):
        """Читает JSON Iconify. Сбой сети превращается в сигнал повторить подбор позже."""
        try:
            response = await self.client.get(ICONIFY + path, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise IconifyUnavailable(f"{path}: {type(exc).__name__}: {exc}"[:300]) from exc

    async def pool(self) -> list[str]:
        """Иконки еды и напитков обоих наборов. Их предлагают модели для каждого продукта, список хранится сутки."""
        if not Iconify._pool or time.monotonic() - Iconify._pool_at > POOL_TTL_SECONDS:
            icons = []
            for prefix in ICON_SETS:
                found = parse_collection(await self._json("/collection", {"prefix": prefix}), prefix)
                if not found:
                    raise IconifyUnavailable(f"в наборе {prefix} нет иконок еды")
                icons += found
            Iconify._pool, Iconify._pool_at = icons, time.monotonic()
        return Iconify._pool

    async def search(self, query: str) -> list[str]:
        """Ищет иконки по английским словам в обоих наборах."""
        return parse_search(await self._json("/search", {"query": query, "prefixes": ",".join(ICON_SETS), "limit": SEARCH_LIMIT}))

    async def svg(self, ref: str) -> bytes | None:
        """Скачивает SVG. Пусто, если иконки нет. Ошибка, если не ответил сам Iconify."""
        prefix, _, name = ref.partition(":")
        try:
            response = await self.client.get(ICON_URL.format(set=prefix, name=name))
        except httpx.HTTPError as exc:
            raise IconifyUnavailable(f"{ref}: {type(exc).__name__}: {exc}"[:300]) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise IconifyUnavailable(f"{ref}: HTTP {response.status_code}")
        data = response.content
        if not data.lstrip().startswith(b"<svg") or len(data) > MAX_BYTES:
            return None
        return data


class ImageFinder:
    """Фоновый подбор иконок для карточек, у которых ещё нет картинки."""

    def __init__(self) -> None:
        """Готовит фоновую задачу подбора."""
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        """Запускает подбор при старте сервера."""
        self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        """Останавливает подбор при выключении сервера."""
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

    async def _loop(self) -> None:
        """Подбирает иконки и ждёт либо новый продукт, либо срок повтора."""
        while True:
            catalog.changed.clear()
            wait = IDLE_SECONDS
            try:
                if not await self.cycle():
                    wait = RETRY_SOON_SECONDS
            except Exception as exc:
                wait = RETRY_SOON_SECONDS
                log_event("app", "error", "Картинки продуктов: сбой", f"{type(exc).__name__}: {exc}"[:300], error_details(exc))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(catalog.changed.wait(), wait)

    async def cycle(self) -> bool:
        """Один проход подбора. Ложь значит, что часть продуктов осталась без картинки и повтор нужен раньше."""
        async with MainSessionLocal() as session:
            await catalog.sync(session)
            await session.commit()
            due = list(
                await session.scalars(
                    select(Product)
                    .where(Product.image_source == "")
                    .where(or_(Product.image_checked_at.is_(None), Product.image_checked_at < now_tz() - RETRY_AFTER))
                    .order_by(Product.id)
                    .limit(BATCH)
                )
            )
        if not due:
            return True
        found = await self.search([(product.id, product.name, product.entry_type, product.image_ref) for product in due])
        return found >= len(due)

    async def search(self, products: list[tuple[int, str, str, str]]) -> int:
        """Ставит иконку каждой карточке. Сохранённую ссылку из бэкапа скачивает как есть, иначе подбирает заново."""
        found = 0
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            iconify = Iconify(client)
            try:
                pending = []
                for product_id, name, entry_type, ref in products:
                    icon = known_icon(ref)
                    data = await iconify.svg(icon) if icon else None
                    if data is not None and await self.save(product_id, icon, data):
                        found += 1
                    elif data is None:
                        pending.append((product_id, name, entry_type))
                if not pending:
                    return found
                pool = await iconify.pool()
                queries = await gemini.plan_icon_queries([name for _, name, _ in pending])
                offers = []
                for _, name, _ in pending:
                    hits: list[str] = []
                    for query in queries.get(name, []):
                        hits += [icon for icon in await iconify.search(query) if icon not in hits and icon not in pool]
                    offers.append((name, hits[:FOUND_LIMIT]))
                choices = await gemini.choose_icons(offers, pool)
                for product_id, name, entry_type in pending:
                    icon = choices.get(name) or FALLBACK.get(entry_type, FALLBACK["food"])
                    data = await iconify.svg(icon)
                    if data is None and icon not in FALLBACK.values():
                        icon = FALLBACK.get(entry_type, FALLBACK["food"])
                        data = await iconify.svg(icon)
                    if data is not None and await self.save(product_id, icon, data):
                        found += 1
                        log_event("app", "info", f"Иконка продукта: {name}", "", {"Иконка": icon})
            except (IconifyUnavailable, gemini.GeminiError) as exc:
                log_event("app", "warning", "Картинки продуктов: подбор недоступен, повторю позже", str(exc)[:300])
        return found

    async def save(self, product_id: int, icon: str, data: bytes) -> bool:
        """Сохраняет иконку, если пользователь за это время не поставил своё фото и не убрал картинку."""
        async with MainSessionLocal() as session:
            product = await session.get(Product, product_id)
            if product is None or product.image_source in ("user", "removed"):
                return False
            product.image, product.image_type, product.image_source = data, "image/svg+xml", "icon"
            product.image_ref = icon
            product.image_checked_at = now_tz()
            await session.commit()
        return True


finder = ImageFinder()
