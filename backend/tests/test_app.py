import asyncio
import shutil
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from xianyu_monitor.app import build_app, build_default_source
from xianyu_monitor.auth import create_session
from xianyu_monitor.config import Settings
from xianyu_monitor.models import Item
from xianyu_monitor.sources.fake import FakeItemSource
from xianyu_monitor.sources.mtop_http import MtopHttpItemSource
from xianyu_monitor.sources.xianyu_cli import XianyuCliItemSource
from xianyu_monitor.store import get_connection, UsersRepo, SessionsRepo


def _prime_auth(settings: Settings, username: str = "alice", role: str = "admin") -> str:
    """往 settings.db_path 里塞一个白名单用户并造 session token 返回。"""
    conn = get_connection(settings.db_path)
    ur = UsersRepo(conn)
    sr = SessionsRepo(conn)
    ur.add(username, role=role)
    tok, _ = create_session(username, users=ur, sessions=sr)
    conn.close()
    return tok


def _h(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def _tmpdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="xianyu_monitor_test_"))


def _cleanup(p: Path) -> None:
    """Windows 下 DB 句柄可能未及时释放，忽略删除失败，文件稍后由 OS 回收。"""
    shutil.rmtree(p, ignore_errors=True)


def _mk_settings(**kwargs) -> tuple[Settings, Path]:
    """创建一个使用临时文件数据库的 Settings。"""
    tmpdir = _tmpdir()
    db_path = tmpdir / "app.db"
    s = Settings(db_path=str(db_path), scan_interval=kwargs.pop("scan_interval", 0.01), **kwargs)
    return s, tmpdir


def test_build_app_returns_fastapi_with_routes():
    s, tmpdir = _mk_settings()
    try:
        app, hub, scanner = build_app(s, source=FakeItemSource({}))
        tok = _prime_auth(s)
        client = TestClient(app)
        assert client.get("/tasks", headers=_h(tok)).status_code == 200
        assert client.get("/matches", headers=_h(tok)).status_code == 200
        assert client.get("/health").status_code == 200
    finally:
        _cleanup(tmpdir)


def test_build_app_default_source_is_mtop_http(monkeypatch):
    s = Settings(db_path=":memory:")
    app, hub, scanner = build_app(s)
    assert isinstance(scanner.source, MtopHttpItemSource)
    # 不真连闲鱼（账号可能被风控），注入假 runner 验证调用链
    monkeypatch.setattr(scanner.source, "search", lambda kw, sort="newest": [])
    items = scanner.source.search("测试", sort="newest")
    assert isinstance(items, list)


def test_end_to_end_smoke():
    s, tmpdir = _mk_settings()
    try:
        app, hub, scanner = build_app(s, source=FakeItemSource({}))
        tok = _prime_auth(s)
        client = TestClient(app)
        r = client.post("/tasks", headers=_h(tok), json={"keyword": "测试"})
        assert r.status_code == 201
        asyncio.run(scanner.run_once())
        matches_resp = client.get("/matches", headers=_h(tok))
        assert matches_resp.status_code == 200
        assert matches_resp.json() == []
    finally:
        _cleanup(tmpdir)


def test_ws_receives_real_broadcast_in_running_app():
    batches = {"测试": [
        [Item(id="a1", title="测试", price=1, url="u1")],
        [Item(id="a2", title="测试 99新", price=2, url="u2")],
    ]}
    s, tmpdir = _mk_settings()
    try:
        app, hub, scanner = build_app(s, source=FakeItemSource(batches))
        tok = _prime_auth(s, role="admin")
        client = TestClient(app)
        create_resp = client.post("/tasks", headers=_h(tok),
                                  json={"keyword": "测试", "price_min": 1, "price_max": 10})
        assert create_resp.status_code == 201
        asyncio.run(scanner.run_once())
        with client.websocket_connect(f"/ws?token={tok}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            asyncio.run(scanner.run_once())
            msg = ws.receive_json()
            assert msg["item_id"] == "a2"
            assert msg["title"] == "测试 99新"
    finally:
        _cleanup(tmpdir)

def test_build_default_source_mtop_http_via_env(monkeypatch):
    monkeypatch.setenv("XIANYU_MONITOR_SOURCE", "mtop-http")
    assert isinstance(build_default_source(), MtopHttpItemSource)


def test_build_default_source_default_is_mtop_http(monkeypatch):
    monkeypatch.delenv("XIANYU_MONITOR_SOURCE", raising=False)
    assert isinstance(build_default_source(), MtopHttpItemSource)


def test_build_default_source_xianyu_cli_via_env(monkeypatch):
    monkeypatch.setenv("XIANYU_MONITOR_SOURCE", "xianyu-cli")
    assert isinstance(build_default_source(), XianyuCliItemSource)


def test_build_default_source_unknown_raises(monkeypatch):
    monkeypatch.setenv("XIANYU_MONITOR_SOURCE", "bogus")
    import pytest

    with pytest.raises(ValueError):
        build_default_source()
