from types import SimpleNamespace

from app.services.media_images import (
    MEDIA_FILENAME_RE,
    _urls_from_response,
    ensure_product_image,
    existing_media_path,
    has_raster_image,
    media_mime,
    product_slug,
    render_product_svg,
)


def test_slug_is_stable_and_safe():
    assert product_slug("Творог 5%") == product_slug("  творог   5% ")
    assert MEDIA_FILENAME_RE.fullmatch(f"{product_slug('Творог 5%')}.svg")
    assert MEDIA_FILENAME_RE.fullmatch(f"{product_slug('Творог 5%')}.png")
    assert "/" not in product_slug("a/b")


def test_svg_escapes_name_and_shows_letter():
    svg = render_product_svg("Молоко <script>")
    assert "<script>" not in svg
    assert "Молоко" in svg
    assert ">М<" in svg


def test_image_is_written_once_without_ai(tmp_path):
    assert ensure_product_image("Гречка с курицей", tmp_path, allow_ai=False) is True
    filename = f"{product_slug('Гречка с курицей')}.svg"
    assert (tmp_path / filename).is_file()
    assert ensure_product_image("Гречка с курицей", tmp_path, allow_ai=False) is False
    assert has_raster_image("Гречка с курицей", tmp_path) is False
    assert existing_media_path("Гречка с курицей", tmp_path).suffix == ".svg"


def test_raster_is_preferred(tmp_path):
    slug = product_slug("Кофе")
    (tmp_path / f"{slug}.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / f"{slug}.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    assert has_raster_image("Кофе", tmp_path) is True
    assert existing_media_path("Кофе", tmp_path).name.endswith(".png")
    assert media_mime(tmp_path / f"{slug}.png") == "image/png"


def test_urls_from_gemini_json_and_grounding():
    response = SimpleNamespace(
        text='{"image_url":"https://upload.wikimedia.org/wikipedia/commons/a/a0/coffee.jpg"}',
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(image=SimpleNamespace(image_uri="https://images.example/tea.png"), web=None),
                        SimpleNamespace(image=None, web=SimpleNamespace(uri="https://cdn.example/bread.webp")),
                    ]
                )
            )
        ],
    )
    urls = _urls_from_response(response)
    assert urls[0].endswith("coffee.jpg")
    assert "https://images.example/tea.png" in urls
    assert "https://cdn.example/bread.webp" in urls
