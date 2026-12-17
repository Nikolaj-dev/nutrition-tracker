import re

PHOTO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
FILE_URL_RE = re.compile(r"/file/d/([A-Za-z0-9_-]{10,128})")
QUERY_URL_RE = re.compile(r"[?&]id=([A-Za-z0-9_-]{10,128})")
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif"}


def normalize_photo_ref(*candidates: object) -> str | None:
    raw = ""
    for candidate in candidates:
        if isinstance(candidate, dict):
            candidate = candidate.get("file_id") or candidate.get("id") or candidate.get("url") or candidate.get("link")
        if isinstance(candidate, str) and candidate.strip():
            raw = candidate.strip()
            break
    if not raw:
        return None
    match = FILE_URL_RE.search(raw) or QUERY_URL_RE.search(raw)
    file_id = match.group(1) if match else raw
    if PHOTO_ID_RE.fullmatch(file_id):
        return file_id
    raise ValueError("Ссылка на фото должна быть ID файла Google Диска или ссылкой drive.google.com")


def sniff_image(data: bytes, declared: str) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        found = "image/jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        found = "image/png"
    elif data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        found = "image/gif"
    elif len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        found = "image/webp"
    elif declared in ALLOWED_IMAGE_TYPES:
        found = declared
    else:
        raise ValueError("Файл не похож на изображение JPEG, PNG, WEBP или GIF")
    if found not in ALLOWED_IMAGE_TYPES:
        raise ValueError("Формат фото не поддерживается")
    return found


def aggregate_products(entries: list) -> list[dict]:
    from app.core.timeutil import num

    grouped: dict[tuple[str, str], list] = {}
    for entry in entries:
        grouped.setdefault((entry.item_name, entry.entry_type), []).append(entry)
    products = []
    for (name, kind), rows in grouped.items():
        ordered = sorted(rows, key=lambda item: (item.recorded_at, item.id))
        latest = ordered[-1]
        photo_file_id = next((item.photo_file_id for item in reversed(ordered) if getattr(item, "photo_file_id", None)), None)
        grams = sum(float(item.grams_est) for item in ordered)
        per_100 = None
        if grams > 0:
            per_100 = {
                "calories": num(sum(float(item.calories) for item in ordered) / grams * 100),
                "protein": num(sum(float(item.protein) for item in ordered) / grams * 100),
                "fat": num(sum(float(item.fat) for item in ordered) / grams * 100),
                "carbs": num(sum(float(item.carbs) for item in ordered) / grams * 100),
            }
        products.append(
            {
                "item_name": name,
                "entry_type": kind,
                "times_eaten": len(ordered),
                "photo_file_id": photo_file_id,
                "per_100": per_100,
                "latest": {
                    "amount_text": latest.amount_text,
                    "grams_est": num(latest.grams_est),
                    "calories": num(latest.calories),
                    "protein": num(latest.protein),
                    "fat": num(latest.fat),
                    "carbs": num(latest.carbs),
                },
            }
        )
    products.sort(key=lambda item: (-item["times_eaten"], item["item_name"].casefold()))
    return products
