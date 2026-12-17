import hashlib
import re
from pathlib import Path
from xml.sax.saxutils import escape

from app.core.config import get_settings

MEDIA_FILENAME_RE = re.compile(r"^[a-z0-9-]{1,64}\.(svg|png|jpe?g|webp)$")
RASTER_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
PALETTE = ("#F6E3B8", "#D5EEF8", "#D9F0D0", "#F6D0D0", "#F8E7A8", "#E7D3C5", "#E5F0C8", "#F4C9D4")
DEFAULT_IMAGE_MODEL = "gemini-2.5-flash-image"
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


def generate_product_image(name: str) -> tuple[bytes, str]:
    label = " ".join(name.strip().split()) or "Продукт"
    settings = get_settings()
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise RuntimeError("В .env не задан GEMINI_API_KEY")
    from google import genai
    from google.genai import types

    preferred = settings.gemini_image_model.strip() or DEFAULT_IMAGE_MODEL
    models = [preferred]
    for candidate in ("gemini-2.5-flash-image", "gemini-3.1-flash-image", "gemini-3.1-flash-lite-image"):
        if candidate not in models:
            models.append(candidate)
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=90_000))
    prompt = (
        f"Создай реалистичную аппетитную фотографию продукта питания «{label}» "
        "на чистом нейтральном фоне. Один предмет крупным планом, без текста, "
        "без логотипов, без водяных знаков, квадратный кадр."
    )
    last_error: Exception | None = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio="1:1"),
                ),
            )
        except Exception as exc:
            last_error = exc
            continue
        for candidate in getattr(response, "candidates", None) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                data = getattr(inline, "data", None) if inline else None
                mime = str(getattr(inline, "mime_type", "") or "image/png")
                if data:
                    if isinstance(data, str):
                        import base64

                        data = base64.b64decode(data)
                    return bytes(data), mime
        last_error = RuntimeError(f"{model}: Gemini не вернул картинку")
    if last_error is not None:
        text = str(last_error)
        if "RESOURCE_EXHAUSTED" in text or "429" in text:
            raise RuntimeError(
                "Квота Gemini на генерацию картинок исчерпана. "
                "Проверьте биллинг и лимиты в Google AI Studio."
            ) from last_error
        raise RuntimeError(f"Gemini не сгенерировал картинку: {last_error}") from last_error
    raise RuntimeError("Gemini не сгенерировал картинку")


def ensure_product_image(name: str, directory: Path | None = None, *, allow_ai: bool = True) -> bool:
    folder = directory or media_directory()
    folder.mkdir(parents=True, exist_ok=True)
    if has_raster_image(name, folder):
        return False

    if allow_ai:
        content, mime = generate_product_image(name)
        suffix = ".jpg" if "jpeg" in mime else ".webp" if "webp" in mime else ".png"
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
