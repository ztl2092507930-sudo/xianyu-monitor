import asyncio

from fastapi.testclient import TestClient

from xianyu_monitor.app import build_app
from xianyu_monitor.config import Settings
from xianyu_monitor.models import Item
from xianyu_monitor.sources.fake import FakeItemSource


def test_build_app_returns_fastapi_with_routes():
    app, hub, scanner = build_app(Settings(db_path=":memory:", scan_interval=0.01))
    client = TestClient(app)
    assert client.get("/tasks").status_code == 200
    assert client.get("/matches").status_code == 200
    assert client.get("/health").status_code == 200


def test_build_app_default_source_is_fake_with_empty_batches():
    """默认 source 是 FakeItemSource({})，search 永远返回空，不触发真实闲鱼。"""
    app, hub, scanner = build_app(Settings(db_path=":memory:"))
    assert isinstance(scanner.source, FakeItemSource)
    assert scanner.source.search("任意词") == []


def test_end_to_end_smoke():
    """插入 task，跑一轮 scanner（FakeItemSource 空 batches，不命中但流程通）。"""
    app, hub, scanner = build_app(Settings(db_path=":memory:", scan_interval=0.01))
    client = TestClient(app)
    r = client.post("/tasks", json={"keyword": "测试"})
    assert r.status_code == 201
    asyncio.run(scanner.run_once())
    assert client.get("/matches").json() == []


def test_ws_receives_real_broadcast_in_running_app():
    """Scanner 命中 -> broadcast -> WS 客户端秒级收到事件。"""
    batches = {"测试": [
        [Item(id="a1", title="测试", price=1, url="u1")],        # 第1轮：冷启动静默
        [Item(id="a2", title="测试 99新", price=2, url="u2")],  # 第2轮：命中并 broadcast
    ]}
    custom_source = FakeItemSource(batches)
    app, hub, scanner = build_app(Settings(db_path=":memory:", scan_interval=0.01),
                                  source=custom_source)
    client = TestClient(app)
    client.post("/tasks", json={"keyword": "测试", "price_min": 1, "price_max": 10})
    asyncio.run(scanner.run_once())   # 第1轮：冷启动静默
    with client.websocket_connect("/ws") as ws:
        asyncio.run(scanner.run_once())   # 第2轮：命中并 broadcast
        msg = ws.receive_json()
        assert msg["item_id"] == "a2"
        assert msg["title"] == "测试 99新"
