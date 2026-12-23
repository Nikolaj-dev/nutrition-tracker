"""Проверки каталога, инбокса Drive и картинок продуктов."""

import asyncio
import base64
from types import SimpleNamespace

import httpx

from app.services import gemini
from app.services.catalog import clean_name, decode_photo, name_key, products_document
from app.services.gdrive import inbox_payload
from app.services.product_images import FALLBACK, Iconify, known_icon, sniff

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def test_name_key_ignores_case_punctuation_and_yo():
    """Ключ названия не зависит от регистра, пунктуации и буквы ё."""
    assert name_key("  Сахар-рафинад ") == name_key("сахар рафинад")
    assert name_key("Молоко 2.5%") == "молоко 2 5%"
    assert name_key("Свёкла") == name_key("свекла")
    assert clean_name("  сахар   белый ") == "Сахар белый"


def test_prompt_carries_the_catalogue_and_one_name_per_product_rule():
    """Промпт передаёт каталог и правило одного названия на продукт."""
    request = gemini.build_request("кубик рафинада", None, [], gemini.catalog_note(["Сахар", "Кофе"]))
    assert "Каталог продуктов пользователя" in request["contents"][-1]["parts"][0]["text"]
    assert "Сахар; Кофе" in request["contents"][-1]["parts"][0]["text"]
    assert "«Сахар», а не «Сахар рафинад»" in gemini.INSTRUCTION
    assert gemini.catalog_note([]) == ""


def test_inbox_note_needs_the_marker_line_unless_it_sits_in_the_inbox_folder():
    """Заметка вне папки инбокса принимается только со строкой-маркером."""
    note = 'Записал кофе.\n**ANEMOBOOK_IMPORT**\n{"entries": []}'
    assert inbox_payload(note, require_marker=True) == '{"entries": []}'
    assert inbox_payload("Инструкция: первой строкой напиши ANEMOBOOK_IMPORT, потом JSON", require_marker=True) is None
    assert inbox_payload('{"item_name": "Кофе"}', require_marker=False) == '{"item_name": "Кофе"}'


def test_catalogue_backup_keeps_spellings_and_icons_but_not_photo_bytes():
    """Бэкап каталога хранит названия и иконки, но не байты фото."""
    products = [
        SimpleNamespace(name="Сахар", key="сахар", entry_type="food", aliases=["сахар рафинад"], image_source="icon", image_ref="noto:candy"),
        SimpleNamespace(name="Кофе", key="кофе", entry_type="drink", aliases=[], image_source="user", image_ref=""),
    ]
    document = products_document(products)
    assert [item["name"] for item in document] == ["Кофе", "Сахар"]
    assert document[1] == {"name": "Сахар", "entry_type": "food", "aliases": ["сахар рафинад"], "image_ref": "noto:candy", "photo": "icon"}
    assert known_icon("noto:candy") == "noto:candy"
    assert known_icon("fluent-emoji-flat:candy") == "" and known_icon("noto:Bad Name") == ""


def test_backed_up_photos_are_checked_before_restore():
    """Фото из бэкапа проверяются до записи в карточку."""
    good = {"name": "Сыр", "mime_type": "image/jpeg", "data": base64.b64encode(JPEG).decode()}
    assert decode_photo(good) == ("Сыр", "image/jpeg", JPEG)
    assert decode_photo({**good, "mime_type": "image/svg+xml"}) is None
    assert decode_photo({**good, "data": "not base64!"}) is None
    assert decode_photo({**good, "name": ""}) is None


def test_user_photos_are_sniffed_by_magic_bytes():
    """Тип своего фото определяется по содержимому файла."""
    assert sniff(JPEG) == "image/jpeg"
    assert sniff(b"RIFF0000WEBPVP8 ") == "image/webp"
    assert sniff(b"<html>") is None


def test_icon_download_asks_for_512px_svg_and_rejects_anything_else():
    """Иконка скачивается как SVG нужного размера, чужой ответ отбрасывается."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/noto/hot-beverage.svg":
            assert request.url.params["width"] == "512"
            return httpx.Response(200, content=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        if request.url.path == "/noto/missing.svg":
            return httpx.Response(404)
        return httpx.Response(200, content=b"<html>not found</html>")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            iconify = Iconify(client)
            return await iconify.svg("noto:hot-beverage"), await iconify.svg("noto:missing"), await iconify.svg("noto:html")

    good, missing, html = asyncio.run(run())
    assert good.startswith(b"<svg") and missing is None and html is None
    assert all(known_icon(icon) == icon for icon in FALLBACK.values())
