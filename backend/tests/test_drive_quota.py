import pytest

from app.services.drive_client import raise_if_storage_quota


def test_storage_quota_error_becomes_readable_message():
    with pytest.raises(RuntimeError, match="нет своего места"):
        raise_if_storage_quota(RuntimeError("HttpError 403 storageQuotaExceeded"))


def test_other_errors_pass_through():
    raise_if_storage_quota(RuntimeError("файл не найден"))
