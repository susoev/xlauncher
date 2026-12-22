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


def test_url_name_from_header_or_query(xl_root):
    """Ссылки файлохранилищ: путь — токен без расширения, имя — в Content-Disposition или ?filename=."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path.startswith("/cd/"):
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''%D1%80%D0%BE%D0%BB%D0%B8%D0%BA.mp4")
            self.end_headers()
            self.wfile.write(b"video")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        out = service.prepare_upload("P1", None, [f"{base}/cd/Tok3n%3D%3D", f"{base}/q/Tok3n?filename=pilot.mp4&x=1",
                                                  f"{base}/plain/cover.jpg"])
    finally:
        srv.shutdown()
    assert [p.name for p in out] == ["ролик.mp4", "pilot.mp4", "cover.jpg"]
    assert out[0].read_bytes() == b"video"
