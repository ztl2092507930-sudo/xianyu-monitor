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


class FakeMatchRepo:
    """记录 list_since 调用；返回预设的 matches。"""

    def __init__(self, matches_by_since):
        # matches_by_since: dict[int, list[Match]]  key=since
        self._data = matches_by_since
        self.calls = []

    def list_since(self, after_id: int, limit: int = 100):
        self.calls.append((after_id, limit))
        return list(self._data.get(after_id, []))


@pytest.mark.asyncio
async def test_connect_replays_missed_matches_when_last_event_id_positive():
    m1 = Match(id=10, task_id=1, item_id="a", title="t1", price=1, url="u1", image=None, created_at=1.0)
    m2 = Match(id=11, task_id=1, item_id="b", title="t2", price=2, url="u2", image=None, created_at=2.0)
    repo = FakeMatchRepo({5: [m1, m2]})
    ws = FakeWebSocket()
    hub = PushHub(match_repo=repo)
    await hub.connect(ws, last_event_id=5)
    assert (5, 100) in repo.calls
    assert [e["event_id"] for e in ws.sent] == [10, 11]


@pytest.mark.asyncio
async def test_connect_does_not_replay_when_last_event_id_zero():
    """首次连接（App 还没收到过任何事件）不补发历史，避免轰炸。"""
    repo = FakeMatchRepo({0: [Match(id=1, task_id=1, item_id="a", title="t",
                                    price=1, url="u", image=None, created_at=0.0)]})
    ws = FakeWebSocket()
    hub = PushHub(match_repo=repo)
    await hub.connect(ws, last_event_id=0)
    assert repo.calls == []
    assert ws.sent == []
