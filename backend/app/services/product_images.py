import asyncio
import contextlib
import io
from dataclasses import dataclass
from datetime import timedelta

import httpx
from PIL import Image, UnidentifiedImageError
from sqlalchemy import or_, select

from app.core.config import get_settings
from app.core.timeutil import now_tz
from app.db.models import Product
from app.db.session import MainSessionLocal
from app.services import catalog, gemini
from app.services.applog import error_details, log_event

# One flat cartoon set keeps every card in the same 2D style; it is the fallback when the stock search finds nothing.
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
RETRY_SOON_SECONDS = 300
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp", b"GIF8": "image/gif"}

PIXABAY_API = "https://pixabay.com/api/"
PIXABAY = "pixabay"
PIXABAY_HOSTS = ("pixabay.com", "cdn.pixabay.com")
PIXABAY_TYPES = ("vector", "illustration")
PIXABAY_PAUSE = 0.7
CANDIDATES = 4
CHOOSE_BATCH = 8
CARD_SIZE = 512
PREVIEW_SIZE = 160
MAX_DOWNLOAD = 5_000_000


class StockUnavailable(Exception):
    """The stock service is down or rate-limited: leave products unsearched and retry on the next cycle."""


class StockKeyRejected(Exception):
    """The API key is wrong: fall back to icons instead of retrying forever."""


@dataclass
class Candidate:
    ref: str
    preview_url: str
    image_url: str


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


def stock_id(ref: str) -> int | None:
    prefix, _, value = (ref or "").partition(":")
    return int(value) if prefix == PIXABAY and value.isdigit() else None


def parse_hits(body) -> list[Candidate]:
    hits = body.get("hits") if isinstance(body, dict) else None
    candidates = []
    for hit in hits or []:
        if not isinstance(hit, dict) or not str(hit.get("id", "")).isdigit():
            continue
        preview, image = str(hit.get("previewURL") or ""), str(hit.get("webformatURL") or "")
        if preview.startswith("https://") and image.startswith("https://"):
            candidates.append(Candidate(f"{PIXABAY}:{hit['id']}", preview, image))
    return candidates


def fit(data: bytes, size: int) -> Image.Image:
    """Scales the picture to fit a size×size square without cropping, centred on a transparent canvas."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            image = source.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"не картинка: {exc}") from exc
    scale = min(size / image.width, size / image.height)
    image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(image, ((size - image.width) // 2, (size - image.height) // 2), image)
    return canvas


def card_webp(data: bytes) -> bytes:
    output = io.BytesIO()
    fit(data, CARD_SIZE).save(output, "WEBP", quality=85, method=6)
    return output.getvalue()


def preview_jpeg(data: bytes) -> bytes:
    """Previews go to Gemini on white, since a transparent background reads as black."""
    image = fit(data, PREVIEW_SIZE)
    flat = Image.new("RGB", image.size, (255, 255, 255))
    flat.paste(image, mask=image)
    output = io.BytesIO()
    flat.save(output, "JPEG", quality=80)
    return output.getvalue()


async def fetch_icon(client: httpx.AsyncClient, icon: str) -> bytes:
    response = await client.get(ICON_URL.format(set=ICON_SET, name=icon))
    response.raise_for_status()
    data = response.content
    if not data.lstrip().startswith(b"<svg") or len(data) > MAX_BYTES:
        raise httpx.HTTPError(f"{icon}: ответ не похож на SVG")
    return data


def relayed(client: httpx.AsyncClient, url: str, params: dict | None = None) -> tuple[str, dict, dict]:
    """Pixabay is unreachable from the server's region, so with the Vercel proxy configured the request goes through it."""
    settings = get_settings()
    proxy_url, token = getattr(settings, "gemini_proxy_url", ""), getattr(settings, "gemini_proxy_token", "")
    params = dict(params or {})
    if proxy_url and token and httpx.URL(url).host in PIXABAY_HOSTS:
        # The API key travels in a header: the target address is written to logs, the key must not be.
        headers = {"x-proxy-token": token}
        if "key" in params:
            headers["x-stock-key"] = str(params.pop("key"))
        final = client.build_request("GET", url, params=params).url
        return f"{proxy_url.rstrip('/')}/api/stock", {"url": str(final)}, headers
    return url, params, {}


async def download(client: httpx.AsyncClient, url: str) -> bytes:
    target, params, headers = relayed(client, url)
    if httpx.URL(url).host in PIXABAY_HOSTS:
        await asyncio.sleep(PIXABAY_PAUSE)
    response = await client.get(target, params=params, headers=headers)
    if response.status_code == 429:
        raise StockUnavailable("Pixabay: лимит запросов")
    response.raise_for_status()
    data = response.content
    if len(data) > MAX_DOWNLOAD or sniff(data) is None:
        raise httpx.HTTPError("ответ не похож на картинку")
    return data


class Pixabay:
    def __init__(self, client: httpx.AsyncClient, key: str) -> None:
        self.client, self.key = client, key

    async def _get(self, params: dict) -> list[Candidate]:
        await asyncio.sleep(PIXABAY_PAUSE)
        try:
            target, query, headers = relayed(self.client, PIXABAY_API, {"key": self.key, "safesearch": "true", **params})
            response = await self.client.get(target, params=query, headers=headers)
        except httpx.HTTPError as exc:
            raise StockUnavailable(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code in (400, 401, 403) and "key" in response.text.lower():
            raise StockKeyRejected(response.text[:200])
        if response.status_code != 200:
            raise StockUnavailable(f"HTTP {response.status_code}: {response.text[:200]}")
        try:
            return parse_hits(response.json())
        except ValueError as exc:
            raise StockUnavailable("некорректный JSON") from exc

    async def search(self, query: str) -> list[Candidate]:
        for image_type in PIXABAY_TYPES:
            hits = await self._get({"q": query, "image_type": image_type, "lang": "en", "per_page": 10})
            if hits:
                return hits[:CANDIDATES]
        return []

    async def by_id(self, image_id: int) -> Candidate | None:
        hits = await self._get({"id": image_id})
        return hits[0] if hits else None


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
        """Returns False when some products were left without a picture (Gemini or Pixabay was down) and a retry is due."""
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
        """Gives each (id, name, entry_type, saved ref) a cartoon picture; returns how many got one.

        A saved ref (from a backup) is downloaded again as is; otherwise Gemini writes stock queries, picks the
        best drawn picture from previews, and the fixed icon set is the fallback.
        """
        key = get_settings().pixabay_api_key.strip()
        found = 0
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            stock = Pixabay(client, key) if key else None
            pending = []
            for product in products:
                restored = await self._restore(client, stock, product)
                if restored is None:
                    return found
                if restored:
                    found += 1
                else:
                    pending.append(product)
            if not pending:
                return found
            try:
                plans = await gemini.plan_images([name for _, name, _, _ in pending], ICONS)
            except gemini.GeminiError:
                return found
            fallback = list(pending)
            if stock is not None:
                try:
                    chosen = await self._from_stock(client, stock, pending, plans)
                except StockKeyRejected as exc:
                    log_event("app", "error", "Картинки продуктов: Pixabay отклонил ключ", str(exc)[:300])
                    chosen = set()
                except (StockUnavailable, gemini.GeminiError) as exc:
                    log_event("app", "warning", "Картинки продуктов: поиск недоступен, повторю позже", str(exc)[:300])
                    return found
                found += len(chosen)
                fallback = [product for product in pending if product[0] not in chosen]
            for product_id, name, entry_type, ref in fallback:
                plan = plans.get(name)
                icon = (plan.icon if plan else "") or known_icon(ref) or FALLBACK.get(entry_type, FALLBACK["food"])
                try:
                    data = await fetch_icon(client, icon)
                except httpx.HTTPError as exc:
                    log_event("app", "warning", "Картинки продуктов: Iconify недоступен", f"{type(exc).__name__}: {exc}"[:300], {"Продукт": name})
                    break
                if await self.save(product_id, "icon", icon_ref(icon), data, "image/svg+xml"):
                    found += 1
                    log_event("app", "info", f"Картинка продукта: {name}", "", {"Иконка": icon})
        return found

    async def _restore(self, client: httpx.AsyncClient, stock: Pixabay | None, product: tuple[int, str, str, str]) -> bool | None:
        """Re-downloads a picture chosen before; False — nothing to restore, None — stop the cycle and retry later."""
        product_id, name, _, ref = product
        image_id = stock_id(ref)
        icon = known_icon(ref)
        try:
            if image_id is not None and stock is not None:
                candidate = await stock.by_id(image_id)
                if candidate is None:
                    return False
                data = card_webp(await download(client, candidate.image_url))
                return await self.save(product_id, "web", candidate.ref, data, "image/webp")
            if icon and stock is None:
                return await self.save(product_id, "icon", ref, await fetch_icon(client, icon), "image/svg+xml")
        except StockUnavailable as exc:
            log_event("app", "warning", "Картинки продуктов: поиск недоступен, повторю позже", str(exc)[:300])
            return None
        except (StockKeyRejected, httpx.HTTPError, ValueError) as exc:
            log_event("app", "warning", f"Картинки продуктов: не восстановилась «{name}»", f"{type(exc).__name__}: {exc}"[:300])
        return False

    async def _from_stock(
        self, client: httpx.AsyncClient, stock: Pixabay, products: list[tuple[int, str, str, str]], plans: dict[str, gemini.ImagePlan]
    ) -> set[int]:
        offers: list[tuple[int, str, list[Candidate], list[tuple[str, bytes]]]] = []
        for product_id, name, _, _ in products:
            plan = plans.get(name)
            candidates: list[Candidate] = []
            for query in plan.queries if plan else []:
                candidates = await stock.search(query)
                if candidates:
                    break
            shown, previews = [], []
            for candidate in candidates:
                try:
                    previews.append(("image/jpeg", preview_jpeg(await download(client, candidate.preview_url))))
                    shown.append(candidate)
                except (httpx.HTTPError, ValueError):
                    continue
            if shown:
                offers.append((product_id, name, shown, previews))
        chosen: set[int] = set()
        for start in range(0, len(offers), CHOOSE_BATCH):
            batch = offers[start : start + CHOOSE_BATCH]
            picks = await gemini.choose_images([(name, previews) for _, name, _, previews in batch])
            for product_id, name, shown, _ in batch:
                if name not in picks:
                    continue
                candidate = shown[picks[name]]
                try:
                    data = card_webp(await download(client, candidate.image_url))
                except (httpx.HTTPError, ValueError) as exc:
                    log_event("app", "warning", f"Картинки продуктов: не скачалась «{name}»", f"{type(exc).__name__}: {exc}"[:300])
                    continue
                if await self.save(product_id, "web", candidate.ref, data, "image/webp"):
                    chosen.add(product_id)
                    log_event("app", "info", f"Картинка продукта: {name}", "", {"Pixabay": candidate.ref})
        return chosen

    async def save(self, product_id: int, source: str, ref: str, data: bytes, mime_type: str) -> bool:
        async with MainSessionLocal() as session:
            product = await session.get(Product, product_id)
            if product is None or product.image_source in ("user", "removed"):
                return False
            product.image, product.image_type, product.image_source = data, mime_type, source
            product.image_ref = ref
            product.image_checked_at = now_tz()
            await session.commit()
        return True


finder = ImageFinder()
