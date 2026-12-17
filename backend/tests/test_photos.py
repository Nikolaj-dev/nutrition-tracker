from datetime import date, datetime

import pytest
from types import SimpleNamespace

from pydantic import ValidationError

from app.core.timeutil import ZONE
from app.schemas.nutrition import InboxEntry
from app.services.backup import canonical_entry
from app.services.photos import aggregate_products, normalize_photo_ref, sniff_image


def entry(**kwargs):
    base = dict(
        id="2026-12-17_08-00-00_1",
        recorded_at=datetime(2026, 12, 17, 8, 0, tzinfo=ZONE),
        consumed_date=date(2026, 12, 17),
        entry_type="food",
        item_name="Творог 5%",
        amount_text="~100 г",
        grams_est=100,
        calories=120,
        protein=17,
        fat=5,
        carbs=3,
        photo_file_id=None,
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_drive_link_becomes_file_id():
    file_id = "1AbCdEfGhIjKlMnOp"
    assert normalize_photo_ref(f"https://drive.google.com/file/d/{file_id}/view") == file_id
    assert normalize_photo_ref(f"https://drive.google.com/uc?id={file_id}&export=download") == file_id
    assert normalize_photo_ref(file_id) == file_id
    assert normalize_photo_ref(None, "", {"url": f"https://drive.google.com/open?id={file_id}"}) == file_id
    assert normalize_photo_ref(None, None) is None


def test_photo_ref_rejects_local_names():
    with pytest.raises(ValueError):
        normalize_photo_ref("творог.jpg")
    with pytest.raises(ValueError):
        normalize_photo_ref("../secrets/credentials.json")


def test_inbox_entry_stores_normalized_photo():
    parsed = InboxEntry.model_validate(
        {
            "id": "2026-12-17_08-00-00_1",
            "recorded_at": "2026-12-17T08:00:00+05:00",
            "consumed_date": "2026-12-17",
            "entry_type": "food",
            "item_name": "Творог 5%",
            "grams_est": 200,
            "calories": 240,
            "protein": 34,
            "fat": 10,
            "carbs": 6,
            "photo": "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing",
        }
    )
    assert parsed.photo_file_id == "1AbCdEfGhIjKlMnOp"


def test_inbox_entry_rejects_bad_photo():
    with pytest.raises(ValidationError):
        InboxEntry.model_validate(
            {
                "id": "2026-12-17_08-00-00_1",
                "recorded_at": "2026-12-17T08:00:00+05:00",
                "consumed_date": "2026-12-17",
                "entry_type": "food",
                "item_name": "Творог 5%",
                "grams_est": 200,
                "calories": 240,
                "protein": 34,
                "fat": 10,
                "carbs": 6,
                "photo_file_id": "не ссылка",
            }
        )


def test_products_use_latest_photo_and_per_100g():
    products = aggregate_products(
        [
            entry(grams_est=100, calories=120, protein=17, fat=5, carbs=3, photo_file_id=None),
            entry(
                id="2026-12-18_08-00-00_1",
                recorded_at=datetime(2026, 12, 18, 8, 0, tzinfo=ZONE),
                grams_est=200,
                calories=240,
                protein=34,
                fat=10,
                carbs=6,
                amount_text="~200 г",
                photo_file_id="1AbCdEfGhIjKlMnOp",
            ),
            entry(id="2026-12-17_09-00-00_1", item_name="Вода", entry_type="drink", grams_est=400, calories=0, protein=0, fat=0, carbs=0),
        ]
    )
    tvorog = next(item for item in products if item["item_name"] == "Творог 5%")
    assert tvorog["times_eaten"] == 2
    assert tvorog["photo_file_id"] == "1AbCdEfGhIjKlMnOp"
    assert tvorog["per_100"]["calories"] == 120
    assert tvorog["per_100"]["protein"] == 17
    assert tvorog["latest"]["amount_text"] == "~200 г"
    assert tvorog["latest"]["calories"] == 240
    assert products[0]["item_name"] == "Творог 5%"


def test_backup_keeps_photo_link_only_when_present():
    plain = entry()
    assert "photo_file_id" not in canonical_entry(plain)
    linked = entry(photo_file_id="1AbCdEfGhIjKlMnOp")
    assert canonical_entry(linked)["photo_file_id"] == "1AbCdEfGhIjKlMnOp"


def test_sniff_jpeg():
    assert sniff_image(b"\xff\xd8\xff" + b"data", "application/octet-stream") == "image/jpeg"
