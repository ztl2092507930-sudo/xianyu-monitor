import asyncio
import pytest

from xianyu_monitor.models import Match, User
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


def _mk_user(uid=1, username="alice", role="user"):
    return User(id=uid, username=username, role=role)


@pytest.mark.asyncio
async def test_broadcast_sends_event_to_single_client():
    ws = FakeWebSocket()
    hub = PushHub()
    user = _mk_user(uid=5, role="admin")
    await hub.connect(ws, user=user, filter_owner=None)
    m = Match(id=42, task_id=1, item_id="a1", title="EOS R6",
              price=9500, url="https://m.x/a1", image="i.jpg", created_at=100.0, owner_id=5)
    await hub.broadcast(m)
    assert len(ws.sent) >= 1
    event = ws.sent[-1]
    assert event["event_id"] == 42
    assert event["task_id"] == 1
    assert event["item_id"] == "a1"
    assert event["title"] == "EOS R6"
    assert event["price"] == 9500
    assert event["url"] == "https://m.x/a1"
    assert event["image"] == "i.jpg"
    assert event["created_at"] == 100.0
    assert event["owner_id"] == 5


@pytest.mark.asyncio
async def test_broadcast_to_multiple_clients():
    ws1, ws2 = FakeWebSocket(), FakeWebSocket()
    hub = PushHub()
    user = _mk_user(uid=1, role="admin")
    await hub.connect(ws1, user=user, filter_owner=None)
    await hub.connect(ws2, user=user, filter_owner=None)
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0, owner_id=1))
    assert len([e for e in ws1.sent if e.get("event_id") == 1]) >= 1
    assert len([e for e in ws2.sent if e.get("event_id") == 1]) >= 1


@pytest.mark.asyncio
async def test_disconnect_removes_client():
    ws = FakeWebSocket()
    hub = PushHub()
    user = _mk_user(uid=1, role="admin")
    await hub.connect(ws, user=user, filter_owner=None)
    hub.disconnect(ws)
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0, owner_id=1))
    events = [e for e in ws.sent if e.get("event_id") == 1]
    assert events == []


@pytest.mark.asyncio
async def test_broadcast_skips_dead_connection():
    ws = FakeWebSocket()
    hub = PushHub()
    user = _mk_user(uid=1, role="admin")
    await hub.connect(ws, user=user, filter_owner=None)
    ws.closed = True
    await hub.broadcast(Match(id=1, task_id=1, item_id="a", title="t",
                              price=1, url="u", image=None, created_at=0.0, owner_id=1))
    assert ws not in hub._clients


class FakeMatchRepo:
    """记录 list 调用；返回预设的 matches。"""

    def __init__(self, matches_by_since):
        self._data = matches_by_since
        self.calls = []

    def list(self, since: int = 0, limit: int = 100, owner_id=None, task_id=None):
        self.calls.append((since, limit, owner_id, task_id))
        return list(self._data.get(since, []))


@pytest.mark.asyncio
async def test_connect_replays_missed_matches_when_last_event_id_positive():
    m1 = Match(id=10, task_id=1, item_id="a", title="t1", price=1, url="u1", image=None, created_at=1.0, owner_id=5)
    m2 = Match(id=11, task_id=1, item_id="b", title="t2", price=2, url="u2", image=None, created_at=2.0, owner_id=5)
    repo = FakeMatchRepo({5: [m1, m2]})
    ws = FakeWebSocket()
    hub = PushHub(match_repo=repo)
    user = _mk_user(uid=5, role="user")
    await hub.connect(ws, user=user, filter_owner=5, last_event_id=5)
    assert (5, 100, 5, None) in repo.calls
    event_ids = [e["event_id"] for e in ws.sent if "event_id" in e]
    assert event_ids == [10, 11]


@pytest.mark.asyncio
async def test_connect_does_not_replay_when_last_event_id_zero():
    repo = FakeMatchRepo({0: [Match(id=1, task_id=1, item_id="a", title="t",
                                    price=1, url="u", image=None, created_at=0.0, owner_id=1)]})
    ws = FakeWebSocket()
    hub = PushHub(match_repo=repo)
    user = _mk_user(uid=1, role="admin")
    await hub.connect(ws, user=user, filter_owner=None, last_event_id=0)
    assert repo.calls == []


@pytest.mark.asyncio
async def test_broadcast_filter_by_owner_user_only_sees_own():
    ws_u1 = FakeWebSocket()
    ws_u2 = FakeWebSocket()
    ws_admin = FakeWebSocket()
    hub = PushHub()
    u1 = _mk_user(uid=1, username="u1", role="user")
    u2 = _mk_user(uid=2, username="u2", role="user")
    admin = _mk_user(uid=99, username="admin", role="admin")
    await hub.connect(ws_u1, user=u1, filter_owner=1)
    await hub.connect(ws_u2, user=u2, filter_owner=2)
    await hub.connect(ws_admin, user=admin, filter_owner=None)

    m_u1 = Match(id=10, task_id=1, item_id="a1", title="T1", price=1, url="u", owner_id=1, created_at=0.0)
    m_u2 = Match(id=20, task_id=2, item_id="a2", title="T2", price=2, url="u", owner_id=2, created_at=0.0)
    await hub.broadcast(m_u1)
    await hub.broadcast(m_u2)

    u1_events = [e["event_id"] for e in ws_u1.sent if "event_id" in e]
    u2_events = [e["event_id"] for e in ws_u2.sent if "event_id" in e]
    admin_events = [e["event_id"] for e in ws_admin.sent if "event_id" in e]
    assert u1_events == [10]
    assert u2_events == [20]
    assert set(admin_events) == {10, 20}
