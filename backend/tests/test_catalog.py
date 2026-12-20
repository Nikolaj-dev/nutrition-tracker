import asyncio

import httpx

from app.services import gemini
from app.services.catalog import clean_name, name_key
from app.services.product_images import find_image, pick_thumbnail, sniff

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


def test_photo_skips_svg_diagrams_and_detects_formats():
    pages = [
        {"index": 1, "title": "Sucrose", "thumbnail": {"source": "https://x/330px-Saccharose2.svg.png"}},
        {"index": 2, "title": "Sugar", "thumbnail": {"source": "https://x/330px-Sugar.jpg"}},
    ]
    assert pick_thumbnail(pages) == ("https://x/330px-Sugar.jpg", "Sugar")
    assert pick_thumbnail([{"index": 1, "title": "Coffee (disambiguation)"}]) is None
    assert sniff(JPEG) == "image/jpeg"
    assert sniff(b"RIFF0000WEBPVP8 ") == "image/webp"
    assert sniff(b"<html>") is None


def test_find_image_prefers_the_english_article_and_falls_back_to_russian_search():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host} {request.url.params.get('titles') or request.url.params.get('gsrsearch') or request.url.path}")
        if request.url.host == "upload.wikimedia.org":
            return httpx.Response(200, content=JPEG)
        params = request.url.params
        if request.url.host == "en.wikipedia.org" and params.get("titles") == "Sugar":
            pages = [{"index": 0, "title": "Sugar", "thumbnail": {"source": "https://upload.wikimedia.org/sugar.jpg"}}]
        elif request.url.host == "ru.wikipedia.org":
            pages = [{"index": 1, "title": "Хлеб", "thumbnail": {"source": "https://upload.wikimedia.org/bread.jpg"}}]
        else:
            pages = []
        return httpx.Response(200, json={"query": {"pages": pages}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await find_image(client, "Сахар", "Sugar"), await find_image(client, "Хлеб серый", "Nonexistent bread")

    sugar, bread = asyncio.run(run())
    assert sugar is not None and sugar.title == "Sugar" and sugar.mime_type == "image/jpeg"
    assert bread is not None and bread.title == "ru: Хлеб"
    assert calls[:2] == ["en.wikipedia.org Sugar", "upload.wikimedia.org /sugar.jpg"]
