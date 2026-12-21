import asyncio
import io
from types import SimpleNamespace

import httpx
from PIL import Image

from app.services import gemini, product_images
from app.services.product_images import ImageFinder, card_webp, parse_hits, preview_jpeg, stock_id

REAL_CLIENT = httpx.AsyncClient


def png(width: int, height: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGBA", (width, height), (200, 120, 0, 255)).save(output, "PNG")
    return output.getvalue()


def hit(image_id: int) -> dict:
    return {
        "id": image_id,
        "previewURL": f"https://cdn.pixabay.com/preview/{image_id}.png",
        "webformatURL": f"https://pixabay.com/get/{image_id}_640.png",
    }


def test_pixabay_hits_become_refs_and_bad_ones_are_dropped():
    body = {"hits": [hit(11), {"id": "x", "previewURL": "https://a", "webformatURL": "https://b"}, {"id": 12, "previewURL": "http://a", "webformatURL": "https://b"}]}
    candidates = parse_hits(body)
    assert [candidate.ref for candidate in candidates] == ["pixabay:11"]
    assert parse_hits({"error": "x"}) == [] and parse_hits(None) == []
    assert stock_id("pixabay:42") == 42 and stock_id("fluent-emoji-flat:egg") is None and stock_id("pixabay:abc") is None


def test_pictures_are_fitted_into_512_square_without_cropping():
    card = Image.open(io.BytesIO(card_webp(png(640, 320))))
    assert card.format == "WEBP" and card.size == (512, 512)
    assert card.getpixel((256, 10))[3] == 0 and card.getpixel((256, 256))[3] == 255
    preview = Image.open(io.BytesIO(preview_jpeg(png(100, 300))))
    assert preview.format == "JPEG" and preview.size == (160, 160) and preview.getpixel((2, 80)) == (255, 255, 255)
    try:
        card_webp(b"\x89PNG broken")
    except ValueError:
        pass
    else:
        raise AssertionError("broken picture accepted")


def test_gemini_answers_are_filtered():
    plans = gemini.parse_plans(
        [
            {"name": "Борщ", "icon": "pot-of-food", "queries": ["borscht", " soup ", "stew"]},
            {"name": "Нечто", "icon": "unicorn", "queries": []},
            {"name": "Сырники", "icon": "unicorn", "queries": ["cheese pancakes"]},
        ],
        product_images.ICONS,
    )
    assert plans["Борщ"] == gemini.ImagePlan("pot-of-food", ["borscht", "soup"])
    assert "Нечто" not in plans and plans["Сырники"] == gemini.ImagePlan("", ["cheese pancakes"])
    choices = gemini.parse_choices(
        [{"name": "Борщ", "choice": 2}, {"name": "Сыр", "choice": 0}, {"name": "Чай", "choice": 9}, {"name": "Кто", "choice": 1}],
        {"Борщ": 3, "Сыр": 2, "Чай": 4},
    )
    assert choices == {"Борщ": 1}


def run_finder(monkeypatch, products, key="k", plans=None, picks=None, pixabay_status=200):
    requests: list[str] = []
    saved: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        if request.url.host == "pixabay.com" and request.url.path == "/api/":
            if pixabay_status != 200:
                return httpx.Response(pixabay_status, text="[ERROR 400] Invalid or missing API key" if pixabay_status == 400 else "busy")
            if "id" in request.url.params:
                return httpx.Response(200, json={"hits": [hit(int(request.url.params["id"]))]})
            query = request.url.params["q"]
            hits = [hit(1), hit(2)] if query == "soup" else []
            return httpx.Response(200, json={"hits": hits})
        if request.url.host == "api.iconify.design":
            return httpx.Response(200, content=b"<svg></svg>")
        return httpx.Response(200, content=png(64, 64))

    monkeypatch.setattr(product_images.httpx, "AsyncClient", lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs))
    monkeypatch.setattr(product_images, "get_settings", lambda: SimpleNamespace(pixabay_api_key=key))
    monkeypatch.setattr(product_images, "PIXABAY_PAUSE", 0)
    shown: list = []

    async def plan_images(names, icons):
        return {name: plan for name, plan in (plans or {}).items() if name in names}

    async def choose_images(groups):
        shown.extend(groups)
        return {name: index for name, index in (picks or {}).items() if name in dict(groups)}

    async def save(self, product_id, source, ref, data, mime_type):
        saved.append((product_id, source, ref, mime_type))
        return True

    monkeypatch.setattr(gemini, "plan_images", plan_images)
    monkeypatch.setattr(gemini, "choose_images", choose_images)
    monkeypatch.setattr(ImageFinder, "save", save)
    found = asyncio.run(ImageFinder().search(products))
    return found, saved, requests, shown


def test_finder_picks_a_drawn_picture_and_falls_back_to_icon(monkeypatch):
    plans = {"Борщ": gemini.ImagePlan("pot-of-food", ["borscht", "soup"]), "Гречка": gemini.ImagePlan("cooked-rice", ["buckwheat"])}
    found, saved, requests, shown = run_finder(monkeypatch, [(1, "Борщ", "food", ""), (2, "Гречка", "food", "")], plans=plans, picks={"Борщ": 1})
    assert found == 2
    assert (1, "web", "pixabay:2", "image/webp") in saved
    assert (2, "icon", "fluent-emoji-flat:cooked-rice", "image/svg+xml") in saved
    assert [name for name, _ in shown] == ["Борщ"] and len(shown[0][1]) == 2
    assert any("image_type=vector" in url for url in requests) and any("image_type=illustration" in url for url in requests)


def test_finder_restores_saved_refs_without_asking_gemini(monkeypatch):
    found, saved, _, shown = run_finder(monkeypatch, [(5, "Суп", "food", "pixabay:77")], plans={})
    assert found == 1 and saved == [(5, "web", "pixabay:77", "image/webp")] and shown == []
    found, saved, requests, _ = run_finder(monkeypatch, [(6, "Яйцо", "food", "fluent-emoji-flat:egg")], key="")
    assert saved == [(6, "icon", "fluent-emoji-flat:egg", "image/svg+xml")]
    assert not any("pixabay" in url for url in requests)


def test_finder_waits_when_pixabay_is_busy_but_uses_icons_for_a_bad_key(monkeypatch):
    plans = {"Борщ": gemini.ImagePlan("pot-of-food", ["soup"])}
    found, saved, _, _ = run_finder(monkeypatch, [(1, "Борщ", "food", "")], plans=plans, pixabay_status=429)
    assert found == 0 and saved == []
    found, saved, _, _ = run_finder(monkeypatch, [(1, "Борщ", "food", "")], plans=plans, pixabay_status=400)
    assert saved == [(1, "icon", "fluent-emoji-flat:pot-of-food", "image/svg+xml")]
