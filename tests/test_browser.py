"""Управление браузером на настоящем Chrome (пропускается, если Chrome нет)."""

import asyncio
import functools
import shutil
import socket
import subprocess
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from xlauncher.core import browser as b

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
pytestmark = pytest.mark.skipif(not CHROME, reason="нет Chrome")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Форма</title></head><body>
<label for="login">Логин</label><input id="login">
<label><input type="checkbox"> Запомнить</label>
<button onclick="document.getElementById('out').textContent='Привет, ' + document.getElementById('login').value + (event.isTrusted ? ' (trusted)' : '')">Войти</button>
<div id="out"></div><a href="two.html">Дальше</a>
<script>window.__mut = 0; new MutationObserver(m => window.__mut += m.length).observe(document, {attributes: true, subtree: true});</script>
</body></html>"""


UPLOAD_PAGE = """<!doctype html><meta charset="utf-8"><title>Аватар</title>
<input type="file" id="hidden" accept="image/*" style="display:none">
<button id="pick" onclick="document.getElementById('hidden').click()">Загрузить аватар</button>
<div id="out"></div>
<script>document.getElementById('hidden').addEventListener('change', e => {
  const f = e.target.files[0]; f.text().then(t => { document.getElementById('out').textContent = 'Файл ' + f.name + ': ' + t; }); });
</script>"""


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    site = tmp_path_factory.mktemp("site")
    (site / "index.html").write_text(PAGE, encoding="utf-8")
    (site / "gap.html").write_text('<meta charset="utf-8"><div style="width:600px"><a href="two.html"><span>https://site</span>'
                                   '<br><br><br><br><h3 style="display:inline">Заголовок</h3></a></div>', encoding="utf-8")
    (site / "upload.html").write_text(UPLOAD_PAGE, encoding="utf-8")
    (site / "icon.html").write_text(ICON_PAGE, encoding="utf-8")
    (site / "two.html").write_text('<meta charset="utf-8"><title>Два</title><p>Вторая страница', encoding="utf-8")
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(site))
    handler.log_message = lambda *a: None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cdp = _port()
    proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--no-first-run",
                             f"--user-data-dir={tmp_path_factory.mktemp('ud')}", f"--remote-debugging-port={cdp}",
                             f"http://127.0.0.1:{srv.server_address[1]}/"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):  # до ~60 с: на CI Chrome иногда стартует долго
        try:
            if b.tabs(cdp):
                break
        except Exception:
            time.sleep(0.2)
    time.sleep(1)
    yield cdp
    proc.terminate()
    proc.wait(10)
    srv.shutdown()


def test_snapshot_type_click_without_dom_traces(chrome):
    async def go():
        snap = await b.snapshot(chrome)
        ref = {e["name"]: e["ref"] for e in snap["elements"]}
        assert {"Логин", "Запомнить", "Войти", "Дальше"} <= set(ref)
        await b.type_text(chrome, ref["Логин"], "Клод")
        await b.click(chrome, ref["Запомнить"])
        await b.click(chrome, ref["Войти"])
        assert (await b.wait_for(chrome, "Привет, Клод (trusted)", 5))["found"]
        after = await b.snapshot(chrome)
        box = next(e for e in after["elements"] if e["name"] == "Запомнить")
        assert "отмечен" in box["extra"]
        async with b.Session(chrome) as s:  # основной мир страницы: никаких изменений атрибутов
            r = await s.send("Runtime.evaluate", {"expression": "window.__mut", "returnByValue": True})
        assert r["result"]["value"] == 0
        assert len(await b.screenshot(chrome)) > 1000
        await b.click(chrome, ref["Дальше"])
        assert (await b.wait_for(chrome, "Вторая страница", 5))["found"]
        with pytest.raises(b.BrowserError, match="снимок заново"):
            await b.click(chrome, "e99999999")

    asyncio.run(go())


def test_click_multiline_link_hits_text_not_gap(chrome):
    """Ссылка из выдачи Google: адрес и заголовок на разных строках, между ними пусто."""

    async def go():
        await b.navigate(chrome, b.tabs(chrome)[0]["url"].rsplit("/", 1)[0] + "/gap.html")
        snap = await b.snapshot(chrome)
        r = await b.click(chrome, snap["elements"][0]["ref"])
        assert r["url"].endswith("/two.html"), r

    asyncio.run(go())


def test_compact_snapshot_find_and_click_text(chrome):
    async def go():
        base = b.tabs(chrome)[0]["url"].rsplit("/", 1)[0]
        await b.navigate(chrome, base + "/index.html")
        compact = await b.snapshot(chrome)
        full = await b.snapshot(chrome, full=True)
        assert all(e["inView"] for e in compact["elements"]) and len(compact["elements"]) <= 40
        assert len(full["elements"]) >= len(compact["elements"])
        assert "Текст на экране" in b.format_snapshot(compact)

        found = await b.find(chrome, "войти")
        assert found and found[0]["role"] == "кнопка"
        await b.type_text(chrome, (await b.find(chrome, "Логин"))[0]["ref"], "Агент")
        r = await b.click_text(chrome, "Войти")
        assert r["clicked"]["name"] == "Войти"
        assert (await b.wait_for(chrome, "Привет, Агент (trusted)", 5))["found"]
        with pytest.raises(b.BrowserError, match="нет элемента"):
            await b.click_text(chrome, "такого текста нет")
        r = await b.click_text(chrome, "Дальше")
        assert r["url"].endswith("/two.html")

    asyncio.run(go())


def test_upload_via_button_and_hidden_input(chrome, tmp_path):
    """Аватар: скрытое поле файла, диалог открывает кнопка. Диалог перехватывается, сайт видит change."""
    f = tmp_path / "аватар.png"
    f.write_text("PNGDATA", encoding="utf-8")

    async def go():
        base = b.tabs(chrome)[0]["url"].rsplit("/", 1)[0]
        await b.navigate(chrome, base + "/upload.html")
        btn = (await b.find(chrome, "Загрузить аватар"))[0]["ref"]
        r = await b.upload(chrome, [str(f)], ref=btn)
        assert r["via"] == "диалог" and r["accept"] == "image/*"
        assert (await b.wait_for(chrome, "Файл аватар.png: PNGDATA", 5))["found"]

        await b.navigate(chrome, base + "/upload.html")  # без ref — единственное поле (скрытое)
        r = await b.upload(chrome, [str(f)])
        assert r["via"] == "поле"
        assert (await b.wait_for(chrome, "Файл аватар.png: PNGDATA", 5))["found"]

        await b.navigate(chrome, base + "/two.html")
        with pytest.raises(b.BrowserError, match="нет поля выбора файла"):
            await b.upload(chrome, [str(f)])
        await b.navigate(chrome, base + "/index.html")
        with pytest.raises(b.BrowserError, match="не открыл выбор файла"):
            await b.upload(chrome, [str(f)], ref=(await b.find(chrome, "Войти"))[0]["ref"], timeout=1.5)

    asyncio.run(go())


ICON_PAGE = """<!doctype html><meta charset="utf-8"><title>Иконка</title><style>body{margin:0}</style>
<div id="ava" style="position:absolute;left:100px;top:100px;width:80px;height:80px;background:#9c6"></div>
<div id="out"></div>
<script>
document.getElementById('ava').addEventListener('click', () => {
  const i = document.createElement('input'); i.type = 'file'; i.accept = 'image/png';
  i.addEventListener('change', () => i.files[0].text().then(t => { out.textContent = 'Аватар ' + i.files[0].name + ': ' + t; }));
  i.click();
});
</script>"""


def test_click_and_upload_at_point(chrome, tmp_path):
    """Кнопка без подписи (нет в снимке): клик и загрузка по точке со скриншота."""
    f = tmp_path / "logo.png"
    f.write_text("LOGO", encoding="utf-8")

    async def go():
        base = b.tabs(chrome)[0]["url"].rsplit("/", 1)[0]
        await b.navigate(chrome, base + "/icon.html")
        async with b.Session(chrome, None) as s:
            dpr = await s.eval("devicePixelRatio") or 1
        r = await b.click_point(chrome, 140 * dpr, 140 * dpr)  # точка на иконке — элемент под ней виден в ответе
        assert r["clicked"]["tag"] == "div"
        await b.navigate(chrome, base + "/icon.html")
        r = await b.upload(chrome, [str(f)], point=(140 * dpr, 140 * dpr))
        assert r["via"] == "диалог" and r["accept"] == "image/png"
        assert (await b.wait_for(chrome, "Аватар logo.png: LOGO", 5))["found"]
        with pytest.raises(b.BrowserError, match="не открыл выбор файла"):
            await b.upload(chrome, [str(f)], point=(10 * dpr, 300 * dpr), timeout=1.5)
        with pytest.raises(b.BrowserError, match="вне видимой части"):
            await b.click_point(chrome, 100000, 10)

    asyncio.run(go())
