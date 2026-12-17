import hashlib
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from app.core.config import get_settings
from app.services.photos import ALLOWED_IMAGE_TYPES, MAX_IMAGE_BYTES, sniff_image

MEDIA_FILENAME_RE = re.compile(r"^[a-z0-9-]{1,64}\.(svg|png|jpe?g|webp)$")
RASTER_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
PALETTE = ("#F6E3B8", "#D5EEF8", "#D9F0D0", "#F6D0D0", "#F8E7A8", "#E7D3C5", "#E5F0C8", "#F4C9D4")
DEFAULT_TEXT_MODEL = "gemini-3.5-flash-lite"
TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "sch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}


def media_directory() -> Path:
    configured = get_settings().media_dir.strip()
    return Path(configured) if configured else Path("Media")


def product_slug(name: str) -> str:
    normalized = " ".join(name.strip().casefold().split()) or "product"
    pieces: list[str] = []
    for char in normalized:
        if char in TRANSLIT:
            pieces.append(TRANSLIT[char])
        elif char.isascii() and char.isalnum():
            pieces.append(char)
        else:
            pieces.append("-")
    base = re.sub(r"-{2,}", "-", "".join(pieces)).strip("-")[:40] or "product"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{base}-{digest}"


def media_paths(name: str, directory: Path | None = None) -> list[Path]:
    folder = directory or media_directory()
    slug = product_slug(name)
    return [folder / f"{slug}{suffix}" for suffix in (".png", ".jpg", ".jpeg", ".webp", ".svg")]


def existing_media_path(name: str, directory: Path | None = None) -> Path | None:
    for path in media_paths(name, directory):
        if path.is_file():
            return path
    return None


def has_raster_image(name: str, directory: Path | None = None) -> bool:
    path = existing_media_path(name, directory)
    return bool(path and path.suffix.lower() in RASTER_SUFFIXES)


def render_product_svg(name: str) -> str:
    label = " ".join(name.strip().split()) or "Продукт"
    color = PALETTE[int(hashlib.sha256(label.casefold().encode("utf-8")).hexdigest(), 16) % len(PALETTE)]
    letter = escape(label[:1].upper())
    lines = _lines(label, 14)[:2]
    text_size = 26 if len(lines) > 1 else 30
    block = len(lines) * (text_size + 6)
    start = 188 - block / 2
    text = "\n".join(
        f'  <text x="128" y="{start + index * (text_size + 6):.0f}" text-anchor="middle" '
        f'font-family="Segoe UI, sans-serif" font-size="{text_size}" font-weight="700" fill="#1F2937">{escape(line)}</text>'
        for index, line in enumerate(lines)
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">\n'
        f'  <rect width="256" height="256" fill="{color}"/>\n'
        '  <circle cx="128" cy="96" r="48" fill="#ffffff" fill-opacity="0.78"/>\n'
        f'  <text x="128" y="112" text-anchor="middle" font-family="Segoe UI, sans-serif" font-size="42" font-weight="700" fill="#1F2937">{letter}</text>\n'
        f"{text}\n"
        "</svg>\n"
    )


def find_product_image_urls(name: str) -> list[str]:
    label = " ".join(name.strip().split()) or "Продукт"
    urls = _gemini_image_urls(label)
    if urls:
        return urls
    urls = _commons_image_urls(label)
    if urls:
        return urls
    raise RuntimeError("Не удалось найти ссылку на фото продукта")


def _gemini_image_urls(label: str) -> list[str]:
    settings = get_settings()
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        return []
    from google import genai
    from google.genai import types

    model = settings.gemini_model.strip() or DEFAULT_TEXT_MODEL
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60_000))
    prompt = (
        f"Найди в интернете прямую ссылку на фотографию продукта «{label}». "
        "Нужна одна аппетитная фотография еды или напитка, желательно Wikimedia Commons, "
        "Unsplash, Pexels или другой открытый CDN. Верни только JSON вида "
        '{"image_url":"https://..."} без пояснений. Ссылка должна вести сразу на jpg/png/webp файл.'
    )
    configs = [
        types.GenerateContentConfig(temperature=0.2, tools=[types.Tool(google_search=types.GoogleSearch())]),
        types.GenerateContentConfig(temperature=0.2),
    ]
    for config in configs:
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
        except Exception:
            continue
        urls = _urls_from_response(response)
        if urls:
            return urls
    return []


def _commons_image_urls(label: str) -> list[str]:
    query = urllib.parse.quote(label)
    api = (
        "https://commons.wikimedia.org/w/api.php"
        f"?action=query&generator=search&gsrsearch={query}&gsrlimit=8"
        "&gsrnamespace=6&prop=imageinfo&iiprop=url|mime&iiurlwidth=640&format=json"
    )
    request = urllib.request.Request(api, headers={"User-Agent": "nutrition-tracker/1.0"}, method="GET")
    context = ssl.create_default_context()
    try:
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return []
    urls: list[str] = []
    pages = ((payload.get("query") or {}).get("pages") or {})
    for page in pages.values():
        for info in page.get("imageinfo") or []:
            mime = str(info.get("mime") or "")
            url = info.get("thumburl") or info.get("url")
            if url and mime.startswith("image/") and mime != "image/svg+xml":
                urls.append(str(url))
    return urls


def download_image_url(url: str) -> tuple[bytes, str]:
    cleaned = url.strip().rstrip(").,;]")
    if not cleaned.lower().startswith(("http://", "https://")):
        raise ValueError("Ссылка на фото должна быть http(s)")
    request = urllib.request.Request(
        cleaned,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; nutrition-tracker/1.0)",
            "Accept": "image/jpeg,image/png,image/webp,image/*;q=0.8,*/*;q=0.5",
        },
        method="GET",
    )
    context = ssl.create_default_context()
    try:
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            declared = str(response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            data = response.read(MAX_IMAGE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Не удалось скачать фото ({exc.code})") from exc
    except Exception as exc:
        raise RuntimeError(f"Не удалось скачать фото: {exc}") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Фото больше 8 МБ")
    if not data:
        raise ValueError("Пустой файл фото")
    return data, sniff_image(data, declared if declared in ALLOWED_IMAGE_TYPES else "")


def fetch_product_image(name: str) -> tuple[bytes, str]:
    last_error: Exception | None = None
    for url in find_product_image_urls(name)[:5]:
        try:
            return download_image_url(url)
        except Exception as exc:
            last_error = exc
            continue
    if last_error is not None:
        raise RuntimeError(f"Не удалось скачать фото по ссылкам Gemini: {last_error}") from last_error
    raise RuntimeError("Не удалось скачать фото по ссылкам Gemini")


def ensure_product_image(name: str, directory: Path | None = None, *, allow_ai: bool = True) -> bool:
    folder = directory or media_directory()
    folder.mkdir(parents=True, exist_ok=True)
    if has_raster_image(name, folder):
        return False

    if allow_ai:
        content, mime = fetch_product_image(name)
        if mime not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("Нужна картинка JPEG, PNG или WEBP")
        suffix = ".jpg" if mime == "image/jpeg" else ".webp" if mime == "image/webp" else ".png"
        path = folder / f"{product_slug(name)}{suffix}"
        if not MEDIA_FILENAME_RE.fullmatch(path.name):
            raise ValueError("Некорректное имя картинки продукта")
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(content)
        temporary.replace(path)
        svg = folder / f"{product_slug(name)}.svg"
        if svg.is_file():
            svg.unlink()
        return True

    svg_path = folder / f"{product_slug(name)}.svg"
    if svg_path.is_file():
        return False
    if not MEDIA_FILENAME_RE.fullmatch(svg_path.name):
        raise ValueError("Некорректное имя картинки продукта")
    temporary = svg_path.with_suffix(".tmp")
    temporary.write_text(render_product_svg(name), encoding="utf-8")
    temporary.replace(svg_path)
    return True


def _urls_from_response(response: object) -> list[str]:
    found: list[str] = []
    text = str(getattr(response, "text", "") or "")
    if text.strip().startswith("{"):
        try:
            payload = json.loads(text)
            for key in ("image_url", "url", "link"):
                value = payload.get(key) if isinstance(payload, dict) else None
                if isinstance(value, str) and value.strip():
                    found.append(value.strip())
        except json.JSONDecodeError:
            pass
    found.extend(URL_RE.findall(text))
    for candidate in getattr(response, "candidates", None) or []:
        meta = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(meta, "grounding_chunks", None) or []:
            image = getattr(chunk, "image", None)
            uri = getattr(image, "image_uri", None) if image else None
            if uri:
                found.append(str(uri))
            web = getattr(chunk, "web", None)
            web_uri = getattr(web, "uri", None) if web else None
            if web_uri and any(web_uri.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
                found.append(str(web_uri))
    cleaned: list[str] = []
    seen: set[str] = set()
    for url in found:
        value = url.strip().rstrip(").,;]")
        lower = value.lower()
        if lower in seen:
            continue
        if not lower.startswith(("http://", "https://")):
            continue
        if any(token in lower for token in ("google.com/search", "bing.com/images", "yandex.ru/images")):
            continue
        seen.add(lower)
        cleaned.append(value)
    return cleaned


def image_url_for(item_name: str, photo_file_id: str | None) -> str:
    if photo_file_id:
        return f"/api/photos/{photo_file_id}"
    path = existing_media_path(item_name)
    if path is None:
        ensure_product_image(item_name, allow_ai=False)
        path = existing_media_path(item_name)
    if path is None:
        return f"/api/media/{product_slug(item_name)}.svg"
    return f"/api/media/{path.name}"


def media_mime(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".svg":
        return "image/svg+xml"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    return "image/png"


def _lines(name: str, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in name.split():
        piece = word if len(word) <= width else word[:width]
        trial = f"{current} {piece}".strip()
        if current and len(trial) > width:
            lines.append(current)
            current = piece
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or ["Продукт"]
