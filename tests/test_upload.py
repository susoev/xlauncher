"""Подготовка файлов для browser_upload: сохранение в кэш профиля, имена, лимиты."""

import base64
import os
import time

import pytest

from xlauncher.core import profiles, service


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_files_saved_with_original_names(xl_root):
    out = service.prepare_upload("P1", [{"name": "аватар.png", "data_base64": _b64(b"img1")},
                                        {"name": "C:\\\\x\\\\cover:1.jpg", "data_base64": _b64(b"img2")}], None)
    assert [p.name for p in out] == ["аватар.png", "cover_1.jpg"]
    assert out[0].read_bytes() == b"img1" and out[1].read_bytes() == b"img2"
    assert all(profiles.cache_dir("P1") in p.parents for p in out)
    assert out[0].parent != out[1].parent


def test_old_uploads_are_cleaned(xl_root):
    old = service.prepare_upload("P1", [{"name": "a.png", "data_base64": _b64(b"x")}], None)[0]
    t = time.time() - 2 * 86400
    os.utime(old.parent, (t, t))
    service.prepare_upload("P1", [{"name": "b.png", "data_base64": _b64(b"y")}], None)
    assert not old.exists()


def test_bad_input(xl_root):
    with pytest.raises(ValueError, match="нет файлов"):
        service.prepare_upload("P1", None, None)
    with pytest.raises(ValueError, match="не base64"):
        service.prepare_upload("P1", [{"name": "a", "data_base64": "@@@"}], None)
    with pytest.raises(ValueError, match="http"):
        service.prepare_upload("P1", None, ["file:///etc/passwd"])
    with pytest.raises(ValueError, match="МБ"):
        big = _b64(b"0" * (service.UPLOAD_MAX_BYTES + 1))
        service.prepare_upload("P1", [{"name": "a", "data_base64": big}], None)
