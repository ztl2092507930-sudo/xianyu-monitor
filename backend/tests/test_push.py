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
