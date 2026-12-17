from app.services.media_images import MEDIA_FILENAME_RE, ensure_product_image, product_slug, render_product_svg


def test_slug_is_stable_and_safe():
    assert product_slug("Творог 5%") == product_slug("  творог   5% ")
    assert MEDIA_FILENAME_RE.fullmatch(f"{product_slug('Творог 5%')}.svg")
    assert "/" not in product_slug("a/b")


def test_svg_escapes_name_and_shows_letter():
    svg = render_product_svg('Молоко <script>')
    assert "<script>" not in svg
    assert "Молоко" in svg
    assert ">М<" in svg


def test_image_is_written_once(tmp_path):
    assert ensure_product_image("Гречка с курицей", tmp_path) is True
    filename = f"{product_slug('Гречка с курицей')}.svg"
    assert (tmp_path / filename).is_file()
    assert ensure_product_image("Гречка с курицей", tmp_path) is False
