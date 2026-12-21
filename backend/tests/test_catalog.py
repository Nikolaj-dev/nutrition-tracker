import asyncio
import base64
from types import SimpleNamespace

import httpx

from app.services import gemini
from app.services.catalog import clean_name, decode_photo, name_key, products_document
from app.services.gdrive import inbox_payload
from app.services.product_images import FALLBACK, ICONS, fetch_icon, known_icon, sniff

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def test_name_key_ignores_case_punctuation_and_yo():
    assert name_key("  Сахар-рафинад ") == name_key("сахар рафинад")
    assert name_key("Молоко 2.5%") == "молоко 2 5%"
    assert name_key("Свёкла") == name_key("свекла")
    assert clean_name("  сахар   белый ") == "Сахар белый"


def test_prompt_carries_the_catalogue_and_one_name_per_product_rule():
    request = gemini.build_request("кубик рафинада", None, [], gemini.catalog_note(["Сахар", "Кофе"]))
    assert "Каталог продуктов пользователя" in request["contents"][-1]["parts"][0]["text"]
    assert "Сахар; Кофе" in request["contents"][-1]["parts"][0]["text"]
    assert "«Сахар», а не «Сахар рафинад»" in gemini.INSTRUCTION
    assert gemini.catalog_note([]) == ""


def test_inbox_note_needs_the_marker_line_unless_it_sits_in_the_inbox_folder():
    note = 'Записал кофе.\n**ANEMOBOOK_IMPORT**\n{"entries": []}'
    assert inbox_payload(note, require_marker=True) == '{"entries": []}'
    assert inbox_payload("Инструкция: первой строкой напиши ANEMOBOOK_IMPORT, потом JSON", require_marker=True) is None
    assert inbox_payload('{"item_name": "Кофе"}', require_marker=False) == '{"item_name": "Кофе"}'


def test_catalogue_backup_keeps_spellings_and_icons_but_not_photo_bytes():
    products = [
        SimpleNamespace(name="Сахар", key="сахар", entry_type="food", aliases=["сахар рафинад"], image_source="icon", image_ref="fluent-emoji-flat:candy"),
        SimpleNamespace(name="Кофе", key="кофе", entry_type="drink", aliases=[], image_source="user", image_ref=""),
    ]
    document = products_document(products)
    assert [item["name"] for item in document] == ["Кофе", "Сахар"]
    assert document[1] == {"name": "Сахар", "entry_type": "food", "aliases": ["сахар рафинад"], "image_ref": "fluent-emoji-flat:candy", "photo": "icon"}
    assert known_icon("fluent-emoji-flat:candy") == "candy"
    assert known_icon("other-set:candy") == "" and known_icon("fluent-emoji-flat:nope") == ""


def test_backed_up_photos_are_checked_before_restore():
    good = {"name": "Сыр", "mime_type": "image/jpeg", "data": base64.b64encode(JPEG).decode()}
    assert decode_photo(good) == ("Сыр", "image/jpeg", JPEG)
    assert decode_photo({**good, "mime_type": "image/svg+xml"}) is None
    assert decode_photo({**good, "data": "not base64!"}) is None
    assert decode_photo({**good, "name": ""}) is None


def test_user_photos_are_sniffed_by_magic_bytes():
    assert sniff(JPEG) == "image/jpeg"
    assert sniff(b"RIFF0000WEBPVP8 ") == "image/webp"
    assert sniff(b"<html>") is None


def test_fetch_icon_asks_for_512px_flat_svg_and_rejects_anything_else():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/hot-beverage.svg"):
            assert request.url.params["width"] == "512"
            return httpx.Response(200, content=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        return httpx.Response(200, content=b"<html>not found</html>")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            good = await fetch_icon(client, "hot-beverage")
            try:
                await fetch_icon(client, "nothing")
            except httpx.HTTPError:
                return good, None
            return good, "accepted"

    good, bad = asyncio.run(run())
    assert good.startswith(b"<svg") and bad is None
    assert len(ICONS) == len(set(ICONS)) and all(icon in ICONS for icon in FALLBACK.values())
