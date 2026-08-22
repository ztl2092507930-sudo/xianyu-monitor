import asyncio
import pytest

from xianyu_monitor.models import Match
from xianyu_monitor.push import PushHub


class FakeWebSocket:
    """模拟 starlette WebSocket 的最小行为：记录所有 send_json 调用。"""

    def __init__(self):
        self.sent = []
        self.closed = False

    async def accept(self):
        self.closed = False

    async def send_json(self, data):
        if self.closed:
            raise RuntimeError("ws closed")
        self.sent.append(data)


@pytest.mark.asyncio
async def test_broadcast_sends_event_to_single_client():
    ws = FakeWebSocket()
    hub = PushHub()
    await hub.connect(ws)
    m = Match(id=42, task_id=1, item_id="a1", title="EOS R6",
              price=9500, url="https://m.x/a1", image="i.jpg", created_at=100.0)
    await hub.broadcast(m)
    assert len(ws.sent) == 1
    event = ws.sent[0]
    assert event["event_id"] == 42
    assert event["task_id"] == 1
    assert event["item_id"] == "a1"
    assert event["title"] == "EOS R6"
    assert event["price"] == 9500
    assert event["url"] == "https://m.x/a1"
    assert event["image"] == "i.jpg"
    assert event["created_at"] == 100.0


@pytest.mark.asyncio
async def test_broadcast_to_multiple_clients():
    ws1, ws2 = FakeWebSocket(), FakeWebSocket()
    hub = PushHub()
    await hub.connect(ws1)
    await hub.connect(ws2)
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0))
    assert len(ws1.sent) == 1
    assert len(ws2.sent) == 1
    assert ws1.sent[0]["event_id"] == 1
    assert ws2.sent[0]["event_id"] == 1


@pytest.mark.asyncio
async def test_disconnect_removes_client():
    ws = FakeWebSocket()
    hub = PushHub()
    await hub.connect(ws)
    hub.disconnect(ws)
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0))
    assert ws.sent == []


@pytest.mark.asyncio
async def test_broadcast_skips_dead_connection():
    ws = FakeWebSocket()
    hub = PushHub()
    await hub.connect(ws)
    ws.closed = True   # 模拟连接已死
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0))
    # 死连接被自动清理，不抛异常
    assert ws not in hub._clients
