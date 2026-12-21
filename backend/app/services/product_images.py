import asyncio
import contextlib
from datetime import timedelta

import httpx
from sqlalchemy import or_, select

from app.core.timeutil import now_tz
from app.db.models import Product
from app.db.session import MainSessionLocal
from app.services import catalog, gemini
from app.services.applog import error_details, log_event

# One flat cartoon set keeps every card in the same 2D style; Gemini only picks from this list.
ICON_SET = "fluent-emoji-flat"
ICON_URL = "https://api.iconify.design/{set}/{name}.svg?width=512&height=512"
ICONS = (
    "amphora avocado baby-bottle bacon bagel baguette-bread banana beans beer-mug bell-pepper bento-box beverage-box "
    "birthday-cake blueberries bottle-with-popping-cork bowl-with-spoon bread broccoli brown-mushroom bubble-tea burrito "
    "butter candy canned-food carrot cheese-wedge cherries chestnut chocolate-bar clinking-beer-mugs clinking-glasses "
    "cocktail-glass coconut cooked-rice cookie cooking crab croissant cucumber cup-with-straw cupcake curry-rice custard "
    "cut-of-meat dango doughnut dumpling ear-of-corn egg eggplant falafel fish-cake-with-swirl flatbread fondue "
    "fork-and-knife-with-plate fortune-cookie french-fries fried-shrimp garlic ginger-root glass-of-milk grapes green-apple "
    "green-salad hamburger honey-pot hot-beverage hot-dog hot-pepper ice ice-cream jar kiwi-fruit leafy-green lemon lime "
    "lobster lollipop mango mate meat-on-bone melon moon-cake mushroom oden olive onion oyster pancakes pea-pod peach "
    "peanuts pear pie pineapple pizza popcorn pot-of-food potato poultry-leg pouring-liquid pretzel red-apple rice-ball "
    "rice-cracker roasted-sweet-potato sake salt sandwich shallow-pan-of-food shaved-ice shortcake shrimp soft-ice-cream "
    "spaghetti squid steaming-bowl strawberry stuffed-flatbread sushi taco takeout-box tamale tangerine "
    "teacup-without-handle teapot tomato tropical-drink tumbler-glass waffle watermelon wine-glass"
).split()
FALLBACK = {"food": "fork-and-knife-with-plate", "drink": "cup-with-straw"}
MAX_BYTES = 200_000
BATCH = 40
RETRY_AFTER = timedelta(days=1)
IDLE_SECONDS = 3600
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp", b"GIF8": "image/gif"}


def sniff(data: bytes) -> str | None:
    for magic, mime_type in IMAGE_TYPES.items():
        if data.startswith(magic):
            if mime_type == "image/webp" and data[8:12] != b"WEBP":
                return None
            return mime_type
    return None


def icon_ref(name: str) -> str:
    return f"{ICON_SET}:{name}"


def known_icon(ref: str) -> str:
    prefix, _, name = (ref or "").partition(":")
    return name if prefix == ICON_SET and name in ICONS else ""


async def fetch_icon(client: httpx.AsyncClient, icon: str) -> bytes:
    response = await client.get(ICON_URL.format(set=ICON_SET, name=icon))
    response.raise_for_status()
    data = response.content
    if not data.lstrip().startswith(b"<svg") or len(data) > MAX_BYTES:
        raise httpx.HTTPError(f"{icon}: ответ не похож на SVG")
    return data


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
                log_event("app", "error", "Картинки продуктов: сбой", f"{type(exc).__name__}: {exc}"[:300], error_details(exc))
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
            await self.search([(product.id, product.name, product.entry_type, known_icon(product.image_ref)) for product in due])

    async def search(self, products: list[tuple[int, str, str, str]]) -> int:
        """Gives each (id, name, entry_type, known icon) a cartoon illustration; returns how many got one."""
        unknown = [name for _, name, _, known in products if not known]
        try:
            picks = await gemini.pick_icons(unknown, ICONS) if unknown else {}
        except gemini.GeminiError:
            return 0
        found_count = 0
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            for product_id, name, entry_type, known in products:
                icon = known or picks.get(name) or FALLBACK.get(entry_type, FALLBACK["food"])
                try:
                    data = await fetch_icon(client, icon)
                except httpx.HTTPError as exc:
                    log_event("app", "warning", "Картинки продуктов: Iconify недоступен", f"{type(exc).__name__}: {exc}"[:300], {"Продукт": name})
                    break
                if await self.save(product_id, icon, data):
                    found_count += 1
                    log_event("app", "info", f"Картинка продукта: {name}", "", {"Иконка": icon})
        return found_count

    async def save(self, product_id: int, icon: str, data: bytes) -> bool:
        async with MainSessionLocal() as session:
            product = await session.get(Product, product_id)
            if product is None or product.image_source in ("user", "removed"):
                return False
            product.image, product.image_type, product.image_source = data, "image/svg+xml", "icon"
            product.image_ref = icon_ref(icon)
            product.image_checked_at = now_tz()
            await session.commit()
        return True


finder = ImageFinder()
