"""Каталог продуктов: одно название на продукт, синонимы и картинки.

Любая новая запись проходит через каталог, поэтому журнал не плодит разные написания одного продукта.
"""

import asyncio
import base64
import binascii
from datetime import date

from sqlalchemy import Text, cast, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import now_tz
from app.db.models import NutritionEntry, Preset, Product

CATALOG_LIMIT = 200
# image_source: "" not searched yet or nothing found, "removed" the user took the photo away and it must not come back.
# "icon" — icon from Iconify (image_ref "iconito:<name>" or "noto:<name>"), "user" — own photo.
PHOTO_SOURCES = ("icon", "user")
AUTO_SOURCES = ("icon",)

# Set whenever a product appears, so the photo finder wakes up without polling.
changed = asyncio.Event()


class CatalogError(ValueError):
    """Ошибка каталога, которую можно показать пользователю: пустое имя или уже существующий продукт."""


def name_key(name: str) -> str:
    """Ключ сравнения названий: без регистра, пунктуации и разницы ё/е."""
    cleaned = "".join(char if char.isalnum() or char == "%" else " " for char in name.lower().replace("ё", "е"))
    return " ".join(cleaned.split())


def clean_name(name: str) -> str:
    """Название для карточки: лишние пробелы убраны, первая буква заглавная."""
    text = " ".join(name.split())[:300]
    return text[:1].upper() + text[1:]


async def find_product(session: AsyncSession, name: str) -> Product | None:
    """Карточка по названию или синониму. Нужна, чтобы запись получила каноническое имя."""
    key = name_key(name)
    if not key:
        return None
    return await session.scalar(select(Product).where(or_(Product.key == key, Product.aliases.contains([key]))))


async def resolve(session: AsyncSession, name: str, entry_type: str) -> str:
    """Каноническое название продукта. Если карточки ещё нет, создаёт её."""
    product = await find_product(session, name)
    if product is not None:
        return product.name
    clean = clean_name(name)
    key = name_key(clean)
    if not key:
        return clean
    await session.execute(
        pg_insert(Product)
        .values(name=clean, key=key, entry_type=entry_type, aliases=[], created_at=now_tz())
        .on_conflict_do_nothing()
    )
    changed.set()
    product = await find_product(session, clean)
    return product.name if product else clean


async def names(session: AsyncSession) -> list[str]:
    """Названия каталога, чаще встречающиеся сверху. Передаются Gemini, чтобы он писал одно имя на продукт."""
    uses = func.count(NutritionEntry.id)
    rows = await session.execute(
        select(Product.name)
        .outerjoin(NutritionEntry, NutritionEntry.item_name == Product.name)
        .group_by(Product.id)
        .order_by(uses.desc(), Product.name)
        .limit(CATALOG_LIMIT)
    )
    return [name for (name,) in rows]


async def sync(session: AsyncSession) -> int:
    """Заводит карточки для названий журнала, которых ещё нет в каталоге. Нужно после восстановления и импорта."""
    rows = await session.execute(select(NutritionEntry.item_name, func.min(NutritionEntry.entry_type)).group_by(NutritionEntry.item_name))
    created = 0
    for name, entry_type in rows:
        if await find_product(session, name) is None:
            await resolve(session, name, entry_type)
            created += 1
    return created


async def rename_entries(session: AsyncSession, keys: set[str], new_name: str) -> set[date]:
    """Переименовывает записи и блюда меню, чьё название сводится к одному из ключей. Возвращает затронутые дни для бэкапа."""
    stored = await session.scalars(select(NutritionEntry.item_name).distinct())
    old_names = [name for name in stored if name != new_name and name_key(name) in keys]
    if not old_names:
        days: set[date] = set()
    else:
        result = await session.execute(
            update(NutritionEntry)
            .where(NutritionEntry.item_name.in_(old_names))
            .values(
                item_name=new_name,
                raw_json=NutritionEntry.raw_json.op("||")(func.jsonb_build_object(cast("item_name", Text), cast(new_name, Text))),
            )
            .returning(NutritionEntry.consumed_date)
        )
        days = {day for (day,) in result}
    presets = await session.scalars(select(Preset))
    for preset in presets:
        if preset.name != new_name and name_key(preset.name) in keys:
            preset.name = new_name
    return days


async def merge(session: AsyncSession, target: Product, sources: list[Product]) -> list[date]:
    """Сливает дубли в одну карточку: записи переименовываются, старые написания становятся синонимами."""
    sources = [source for source in sources if source.id != target.id]
    if not sources:
        raise CatalogError("Выберите хотя бы один другой продукт")
    keys = {key for source in sources for key in (source.key, *source.aliases)}
    days = await rename_entries(session, keys, target.name)
    target.aliases = sorted((set(target.aliases) | keys) - {target.key})
    if target.image_source not in PHOTO_SOURCES:
        donor = next((source for source in sources if source.image_source in PHOTO_SOURCES), None)
        if donor is not None:
            await session.refresh(donor, ["image"])
            target.image, target.image_type, target.image_source = donor.image, donor.image_type, donor.image_source
            target.image_ref, target.image_checked_at = donor.image_ref, donor.image_checked_at
    for source in sources:
        await session.delete(source)
    return sorted(days)


async def rename(session: AsyncSession, product: Product, new_name: str) -> list[date]:
    """Меняет название карточки и всех её записей. Старое название остаётся синонимом."""
    clean = clean_name(new_name)
    key = name_key(clean)
    if not key:
        raise CatalogError("Название не может быть пустым")
    other = await find_product(session, clean)
    if other is not None and other.id != product.id:
        raise CatalogError(f"«{other.name}» уже есть в каталоге — объедините продукты вместо переименования")
    keys = {product.key, *product.aliases}
    old_key = product.key
    product.name, product.key = clean, key
    product.aliases = sorted(({*product.aliases, old_key}) - {key})
    if key != old_key and product.image_source in ("", *AUTO_SOURCES):
        product.image, product.image_type, product.image_source = None, "", ""
        product.image_ref, product.image_checked_at = "", None
        changed.set()
    return sorted(await rename_entries(session, keys, clean))


def products_document(products: list[Product]) -> list[dict]:
    """Каталог для бэкапа: названия, синонимы и ссылки на иконки. Свои фото лежат в отдельном документе."""
    return [
        {
            "name": product.name,
            "entry_type": product.entry_type,
            "aliases": list(product.aliases or []),
            "image_ref": product.image_ref if product.image_source in AUTO_SOURCES else "",
            "photo": product.image_source,
        }
        for product in sorted(products, key=lambda item: item.key)
    ]


PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_PHOTO_BYTES = 2_000_000


async def photos_document(session: AsyncSession) -> list[dict]:
    """Свои фото продуктов в base64. Отдельно от каталога, чтобы зеркало дня не тащило картинки."""
    rows = await session.execute(select(Product.name, Product.image_type, Product.image).where(Product.image_source == "user").order_by(Product.key))
    return [
        {"name": name, "mime_type": mime_type, "data": base64.b64encode(data).decode("ascii")}
        for name, mime_type, data in rows
        if data and mime_type in PHOTO_TYPES
    ]


def decode_photo(item) -> tuple[str, str, bytes] | None:
    """Достаёт фото из документа бэкапа. Битую или слишком большую картинку пропускает."""
    if not isinstance(item, dict) or item.get("mime_type") not in PHOTO_TYPES:
        return None
    try:
        data = base64.b64decode(str(item.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        return None
    name = str(item.get("name") or "")
    if not name or not data or len(data) > MAX_PHOTO_BYTES:
        return None
    return name, item["mime_type"], data


async def apply_photos(session: AsyncSession, document) -> int:
    """Возвращает свои фото на карточки по названию или синониму."""
    if not isinstance(document, list):
        return 0
    restored = 0
    for item in document:
        photo = decode_photo(item)
        if photo is None:
            continue
        name, mime_type, data = photo
        product = await find_product(session, name)
        if product is None:
            continue
        product.image, product.image_type, product.image_source = data, mime_type, "user"
        product.image_ref, product.image_checked_at = "", now_tz()
        restored += 1
    return restored


async def apply_document(session: AsyncSession, document) -> int:
    """Восстанавливает карточки из бэкапа. Иконки потом скачиваются заново по ссылке, свои фото кладёт apply_photos."""
    if not isinstance(document, list):
        return 0
    restored = 0
    for item in document:
        if not isinstance(item, dict):
            continue
        clean = clean_name(str(item.get("name") or ""))
        key = name_key(clean)
        if not key:
            continue
        aliases = sorted({name_key(str(alias)) for alias in item.get("aliases") or []} - {key, ""})
        ref = str(item.get("image_ref") or "")[:200]
        source = "removed" if item.get("photo") == "removed" else ""
        product = await session.scalar(select(Product).where(Product.key == key))
        if product is None:
            product = Product(name=clean, key=key, entry_type="drink" if item.get("entry_type") == "drink" else "food", created_at=now_tz())
            session.add(product)
        product.aliases = aliases
        if product.image_source not in PHOTO_SOURCES:
            product.image, product.image_type, product.image_source = None, "", source
            product.image_ref, product.image_checked_at = ref, None
        restored += 1
    changed.set()
    return restored
