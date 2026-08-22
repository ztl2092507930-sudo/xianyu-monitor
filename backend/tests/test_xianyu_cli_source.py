import json
import os
import shutil
import sys

import pytest

from xianyu_monitor.sources import xianyu_cli
from xianyu_monitor.sources.xianyu_cli import XianyuCliItemSource


def _src(runner, **kw):
    return XianyuCliItemSource(runner=runner, pages=1, **kw)


def test_search_parses_normalized_items():
    payload = [
        {"item_id": "a1", "title": "EOS R6", "price": "9500",
         "link": "https://m.x/a1", "image_url": "https://m/x.jpg"},
        {"item_id": "a2", "title": "EOS R6 99新", "price": "9000元",
         "link": "https://m.x/a2", "image_url": None},
    ]
    captured = {}

    def runner(args):
        captured["args"] = args
        return json.dumps(payload)

    items = _src(runner).search("EOS R6", sort="newest")
    assert [i.id for i in items] == ["a1", "a2"]
    assert items[0].title == "EOS R6"
    assert items[0].price == 9500
    assert items[1].price == 9000
    assert items[0].url == "https://m.x/a1"
    assert items[0].image == "https://m/x.jpg"
    assert items[1].image is None
    # 参数构造
    assert captured["args"][:3] == ["xianyu", "search", "EOS R6"]
    assert "--sort" in captured["args"] and "latest" in captured["args"]
    assert "--format" in captured["args"] and "json" in captured["args"]
    assert "--no-dedupe" in captured["args"]


def test_search_skips_items_without_id():
    payload = [
        {"item_id": "", "title": "x", "price": "1", "link": "u", "image_url": None},
        {"item_id": "a1", "title": "y", "price": "2", "link": "u2", "image_url": None},
    ]

    def runner(args):
        return json.dumps(payload)

    assert [i.id for i in _src(runner).search("k")] == ["a1"]


def test_search_non_json_raises():
    def runner(args):
        return "not json"

    with pytest.raises(RuntimeError):
        _src(runner).search("k")


def test_search_non_list_returns_empty():
    def runner(args):
        return json.dumps({"not": "a list"})

    assert _src(runner).search("k") == []


def test_search_runner_error_propagates():
    def runner(args):
        raise RuntimeError("exit 1")

    with pytest.raises(RuntimeError):
        _src(runner).search("k")


def test_price_parse_handles_garbage():
    payload = [{"item_id": "a1", "title": "t", "price": "面议",
                "link": "u", "image_url": None}]

    def runner(args):
        return json.dumps(payload)

    assert _src(runner).search("k")[0].price == 0


def test_storage_state_adds_flag():
    captured = {}

    def runner(args):
        captured["args"] = args
        return json.dumps([])

    _src(runner, storage_state="./state.json").search("k")
    assert "--storage-state" in captured["args"]
    assert "./state.json" in captured["args"]


def test_health_ok_when_logged_in():
    def runner(args):
        assert args == ["xianyu", "status"]
        return "Logged in as user 123"
    assert _src(runner).health_check().state == "ok"


def test_health_captcha_when_not_logged_in():
    def runner(args):
        return "Not logged in"
    assert _src(runner).health_check().state == "captcha"


def test_health_captcha_when_unknown():
    def runner(args):
        return "??"
    assert _src(runner).health_check().state == "captcha"


def test_health_ok_when_status_json_logged_in_true():
    def runner(args):
        return json.dumps({
            "state_path": "/x.json", "exists": True,
            "logged_in": True, "cookie_count": 12, "goofish_cookie_count": 3,
        })
    assert _src(runner).health_check().state == "ok"


def test_health_captcha_when_status_json_logged_in_false():
    def runner(args):
        return json.dumps({
            "state_path": "/x.json", "exists": False,
            "logged_in": False, "cookie_count": 0, "goofish_cookie_count": 0,
        })
    h = _src(runner).health_check()
    assert h.state == "captcha"
    assert "xianyu login" in h.detail


def test_health_captcha_when_status_json_missing_logged_in():
    def runner(args):
        return json.dumps({"state_path": "/x.json"})
    h = _src(runner).health_check()
    assert h.state == "captcha"


def test_health_down_on_runner_error():
    def runner(args):
        raise RuntimeError("boom")
    assert _src(runner).health_check().state == "down"


def test_find_xianyu_bin_prefers_which(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/xianyu")
    assert xianyu_cli._find_xianyu_bin() == "/usr/local/bin/xianyu"


def test_find_xianyu_bin_falls_back_to_scripts_dir(monkeypatch, tmp_path):
    base = tmp_path / "pyhome"
    base.mkdir()
    (base / "python.exe").write_text("")
    (base / "Scripts").mkdir()
    bin_path = base / "Scripts" / "xianyu.exe"
    bin_path.write_text("")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "executable", str(base / "python.exe"))
    assert xianyu_cli._find_xianyu_bin() == str(bin_path)


def test_find_xianyu_bin_falls_back_to_bare_name_when_nothing_found(monkeypatch, tmp_path):
    base = tmp_path / "pyhome"
    base.mkdir()
    (base / "python.exe").write_text("")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "executable", str(base / "python.exe"))
    assert xianyu_cli._find_xianyu_bin() == "xianyu"


def test_default_runner_replaces_bare_xianyu_with_resolved_bin(monkeypatch):
    monkeypatch.setattr(xianyu_cli, "_find_xianyu_bin", lambda: "/resolved/xianyu.exe")
    captured = {}

    import subprocess as _sp

    class FakeProc:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(args, **kw):
        captured["args"] = args
        captured.update(kw)
        return FakeProc()

    monkeypatch.setattr(_sp, "run", fake_run)
    xianyu_cli._default_runner(["xianyu", "status"])
    assert captured["args"][0] == "/resolved/xianyu.exe"
    assert captured["args"][1] == "status"


def test_default_runner_forces_utf8_to_avoid_gbk_crash(monkeypatch):
    """xianyu-cli 在 Windows 默认 GBK 编码下 print 含 ¥ 等字符会崩，
    必须给子进程设 PYTHONIOENCODING=utf-8 并按 utf-8 解码。"""
    captured = {}

    import subprocess as _sp

    class FakeProc:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(args, **kw):
        captured.update(kw)
        return FakeProc()

    monkeypatch.setattr(_sp, "run", fake_run)
    xianyu_cli._default_runner(["xianyu", "search", "k"])
    assert captured.get("encoding") == "utf-8"
    assert captured.get("errors") == "replace"
    env = captured.get("env") or {}
    assert env.get("PYTHONIOENCODING") == "utf-8"
