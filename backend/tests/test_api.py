import pytest
from fastapi.testclient import TestClient

from xianyu_monitor.api import create_app
from xianyu_monitor.models import Match, Task
from xianyu_monitor.push import PushHub
from xianyu_monitor.store import get_connection, TaskRepo, MatchRepo, HealthRepo


def _build_app():
    conn = get_connection(":memory:")
    task_repo = TaskRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    hub = PushHub(match_repo=match_repo)
    app = create_app(task_repo=task_repo, match_repo=match_repo,
                     health_repo=health_repo, push_hub=hub)
    return app, hub, match_repo, task_repo


def test_ws_replays_missed_matches_by_last_event_id():
    """WS 连接时带 last_event_id，应立即收到补发的历史 matches。"""
    app, hub, match_repo, _ = _build_app()
    match_repo.insert(Match(id=None, task_id=1, item_id="a", title="T1",
                            price=1, url="u1", image=None, created_at=1.0))
    match_repo.insert(Match(id=None, task_id=1, item_id="b", title="T2",
                            price=2, url="u2", image=None, created_at=2.0))
    first_id = match_repo.list_since(0)[0].id

    with TestClient(app) as client:
        with client.websocket_connect(f"/ws?last_event_id={first_id}") as ws:
            msg = ws.receive_json()
            assert msg["event_id"] > first_id
            assert msg["title"] == "T2"


def test_list_tasks_returns_all_including_disabled():
    app, hub, _, task_repo = _build_app()
    task_repo.upsert(Task(keyword="EOS R6", price_min=8000, price_max=12000,
                          exclude_words=["回收"], enabled=True))
    task_repo.upsert(Task(keyword="Z6", price_min=5000, price_max=10000,
                          enabled=False))
    client = TestClient(app)
    r = client.get("/tasks")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    keywords = {t["keyword"] for t in data}
    assert keywords == {"EOS R6", "Z6"}
    z6 = next(t for t in data if t["keyword"] == "Z6")
    assert z6["enabled"] is False
