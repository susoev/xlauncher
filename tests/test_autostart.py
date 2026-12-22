"""Автозапуск с Windows: включается сам один раз, выбор владельца не перебивается."""

import sys

import pytest

from xlauncher import paths, settings
from xlauncher.core import service


@pytest.fixture
def reg(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(service, "_run_value", lambda: store.get("v"))
    monkeypatch.setattr(service, "_run_write", lambda v: store.pop("v", None) if v is None else store.update(v=v))
    (paths.root() / "xlauncher.exe").write_bytes(b"")
    return store


def test_first_start_enables(reg):
    assert service.autostart_ensure() == "enabled"
    assert reg["v"] == f'"{paths.root() / "xlauncher.exe"}" --minimized'
    assert settings.load()["autostart_auto"] is True
    assert service.autostart_ensure() == "ok"


def test_owner_choice_kept(reg):
    service.autostart_ensure()
    service.autostart_set(False)
    assert "v" not in reg
    assert service.autostart_ensure() == "ok"
    assert "v" not in reg


def test_stale_path_fixed(reg):
    service.autostart_ensure()
    reg["v"] = r'"D:\old\xlauncher.exe" --minimized'
    assert service.autostart_ensure() == "fixed"
    assert reg["v"] == service._run_command()


def test_source_run_skipped(reg):
    (paths.root() / "xlauncher.exe").unlink()
    assert service.autostart_ensure() == "skip"
    assert "v" not in reg


def test_flag_not_moved():
    from xlauncher.core import move

    settings.save({"autostart_auto": True, "monitor_interval_min": 5})
    assert "autostart_auto" not in move.portable_settings()
