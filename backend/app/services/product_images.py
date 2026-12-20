import asyncio
import contextlib
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy import or_, select

from app.core.timeutil import now_tz
from app.db.models import Product
from app.db.session import MainSessionLocal
from app.services import catalog, gemini
from app.services.applog import error_details, log_event

# Wikimedia answers 403 to user agents without a contact URL.
USER_AGENT = "AnemoBook/1.0 (https://anemobook.duckdns.org; personal nutrition tracker)"
WIKI_API = "https://{lang}.wikipedia.org/w/api.php"
THUMB_PX = 320
MAX_BYTES = 2_000_000
BATCH = 20
RETRY_AFTER = timedelta(days=7)
IDLE_SECONDS = 3600
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp", b"GIF8": "image/gif"}


@dataclass
class Found:
    data: bytes
    mime_type: str
    title: str


def sniff(data: bytes) -> str | None:
    for magic, mime_type in IMAGE_TYPES.items():
        if data.startswith(magic):
            if mime_type == "image/webp" and data[8:12] != b"WEBP":
                return None
            return mime_type
    return None


def pick_thumbnail(pages: list[dict]) -> tuple[str, str] | None:
    """The first page whose lead image is a photo; SVG thumbnails are formulas, maps and logos."""
    for page in sorted(pages, key=lambda item: item.get("index", 0)):
        source = (page.get("thumbnail") or {}).get("source", "")
        if source and ".svg" not in source.lower():
            return source, page.get("title", "")
    return None


async def wiki_lookup(client: httpx.AsyncClient, lang: str, params: dict) -> tuple[str, str] | None:
    query = {"action": "query", "prop": "pageimages", "piprop": "thumbnail", "pithumbsize": THUMB_PX, "format": "json", "formatversion": 2, **params}
    response = await client.get(WIKI_API.format(lang=lang), params=query)
    response.raise_for_status()
    return pick_thumbnail(response.json().get("query", {}).get("pages", []))


async def find_image(client: httpx.AsyncClient, name: str, title: str) -> Found | None:
    attempts = []
    if title:
        attempts += [("en", {"titles": title, "redirects": 1}), ("en", {"generator": "search", "gsrsearch": title, "gsrlimit": 3})]
    attempts.append(("ru", {"generator": "search", "gsrsearch": name, "gsrlimit": 3}))
    for lang, params in attempts:
        hit = await wiki_lookup(client, lang, params)
        if hit is None:
            continue
        url, page = hit
        response = await client.get(url)
        if response.status_code != 200 or len(response.content) > MAX_BYTES:
            continue
        mime_type = sniff(response.content)
        if mime_type:
            return Found(response.content, mime_type, page if lang == "en" else f"ru: {page}")
    return None


class ImageFinder:
    def __init__(self) -> None:
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

    async def _loop(self) -> None:
        while True:
            catalog.changed.clear()
            try:
                await self.cycle()
            except Exception as exc:
                log_event("app", "error", "Поиск фото продуктов: сбой", f"{type(exc).__name__}: {exc}"[:300], error_details(exc))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(catalog.changed.wait(), IDLE_SECONDS)

    async def cycle(self) -> None:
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
        if due:
            await self.search([(product.id, product.name, product.wiki_title) for product in due])

    async def search(self, products: list[tuple[int, str, str]]) -> int:
        """Looks up photos for (id, name, known article title) triples; returns how many were found."""
        unknown = [name for _, name, title in products if not title]
        try:
            titles = await gemini.wiki_titles(unknown)
        except gemini.GeminiError:
            titles = {}
        found_count = 0
        async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            for product_id, name, known in products:
                title = known or titles.get(name, "")
                try:
                    found = await find_image(client, name, title)
                except httpx.HTTPError as exc:
                    log_event("app", "warning", "Фото продуктов: Википедия недоступна", f"{type(exc).__name__}: {exc}"[:300], {"Продукт": name})
                    await self.save(product_id, name, None, title, checked=False)
                    break
                await self.save(product_id, name, found, title)
                found_count += found is not None
        return found_count

    async def save(self, product_id: int, name: str, found: Found | None, title: str, checked: bool = True) -> None:
        async with MainSessionLocal() as session:
            product = await session.get(Product, product_id)
            if product is None or product.image_source == "user":
                return
            product.wiki_title = found.title if found is not None else title
            if checked:
                product.image_checked_at = now_tz()
            if found is not None:
                product.image, product.image_type, product.image_source = found.data, found.mime_type, "wiki"
            await session.commit()
        if not checked:
            return
        if found is None:
            log_event("app", "info", f"Фото не найдено: {name}", "Можно загрузить своё в карточке продукта")
        else:
            log_event("app", "info", f"Фото продукта: {name}", "", {"Статья Википедии": found.title, "Размер, КБ": round(len(found.data) / 1024, 1)})


finder = ImageFinder()
