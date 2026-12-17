import hashlib
import re
from pathlib import Path
from xml.sax.saxutils import escape

from app.core.config import get_settings

MEDIA_FILENAME_RE = re.compile(r"^[a-z0-9-]{1,64}\.svg$")
PALETTE = ("#F6E3B8", "#D5EEF8", "#D9F0D0", "#F6D0D0", "#F8E7A8", "#E7D3C5", "#E5F0C8", "#F4C9D4")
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


def ensure_product_image(name: str, directory: Path | None = None) -> bool:
    folder = directory or media_directory()
    filename = f"{product_slug(name)}.svg"
    if not MEDIA_FILENAME_RE.fullmatch(filename):
        raise ValueError("Некорректное имя картинки продукта")
    path = folder / filename
    if path.is_file():
        return False
    folder.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(render_product_svg(name), encoding="utf-8")
    temporary.replace(path)
    return True


def image_url_for(item_name: str, photo_file_id: str | None) -> str:
    if photo_file_id:
        return f"/api/photos/{photo_file_id}"
    ensure_product_image(item_name)
    return f"/api/media/{product_slug(item_name)}.svg"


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
