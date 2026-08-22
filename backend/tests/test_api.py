import pytest
from fastapi.testclient import TestClient

from xianyu_monitor.api import create_app
from xianyu_monitor.models import Health, Match, Task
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


def test_create_task_returns_201_with_id():
    app, hub, _, task_repo = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", json={
        "keyword": "EOS R6",
        "price_min": 8000,
        "price_max": 12000,
        "exclude_words": ["回收"],
        "enabled": True,
    })
    assert r.status_code == 201
    body = r.json()
    assert body["id"] > 0
    assert body["keyword"] == "EOS R6"
    assert body["enabled"] is True
    tasks = task_repo.list_all()
    assert len(tasks) == 1
    assert tasks[0].keyword == "EOS R6"


def test_create_task_keyword_required():
    app, hub, _, _ = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", json={"price_min": 100})
    assert r.status_code == 422


def test_delete_task_returns_204_and_removes():
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="Z6", price_min=5000, price_max=10000))
    client = TestClient(app)
    r = client.delete(f"/tasks/{new_id}")
    assert r.status_code == 204
    assert task_repo.list_all() == []


def test_delete_unknown_task_returns_404():
    app, hub, _, _ = _build_app()
    client = TestClient(app)
    r = client.delete("/tasks/9999")
    assert r.status_code == 404


def test_patch_task_updates_single_field_preserves_others():
    """PATCH 只传 enabled=False，其余字段必须原样保留。"""
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="EOS R6", price_min=8000,
                                   price_max=12000, exclude_words=["回收"],
                                   enabled=True))
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", json={"enabled": False})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == new_id
    assert body["enabled"] is False
    assert body["keyword"] == "EOS R6"
    assert body["price_min"] == 8000
    assert body["price_max"] == 12000
    assert body["exclude_words"] == ["回收"]
    persisted = task_repo.list_all()[0]
    assert persisted.enabled is False
    assert persisted.keyword == "EOS R6"


def test_patch_task_updates_multiple_fields():
    """PATCH 同时改 keyword 与 price_max，未提供的 price_min 保留。"""
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="EOS R6", price_min=8000,
                                   price_max=12000, enabled=True))
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", json={
        "keyword": "EOS R6 II", "price_max": 15000,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["keyword"] == "EOS R6 II"
    assert body["price_max"] == 15000
    assert body["price_min"] == 8000


def test_patch_task_replace_exclude_words_list():
    """PATCH exclude_words 整体替换为新列表。"""
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="Z6", exclude_words=["回收"]))
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", json={"exclude_words": ["回收", "换购"]})
    assert r.status_code == 200
    assert r.json()["exclude_words"] == ["回收", "换购"]
    assert task_repo.list_all()[0].exclude_words == ["回收", "换购"]


def test_patch_task_clear_price_with_explicit_null():
    """显式传 null 应清空字段（区别于未提供=保留）。"""
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="Z6", price_min=5000, price_max=10000))
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", json={"price_min": None})
    assert r.status_code == 200
    assert r.json()["price_min"] is None
    assert r.json()["price_max"] == 10000  # 未提供，保留


def test_patch_unknown_task_returns_404():
    app, hub, _, _ = _build_app()
    client = TestClient(app)
    r = client.patch("/tasks/9999", json={"enabled": False})
    assert r.status_code == 404


def test_patch_empty_body_returns_task_unchanged():
    """空 body 的 PATCH 不修改任何字段，返回当前任务。"""
    app, hub, _, task_repo = _build_app()
    new_id = task_repo.upsert(Task(keyword="Z6", price_min=5000, enabled=True))
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["keyword"] == "Z6"
    assert body["price_min"] == 5000
    assert body["enabled"] is True


def _seed_matches(match_repo, n):
    """插入 n 条 match，返回自增 id 列表。"""
    ids = []
    for i in range(n):
        mid = match_repo.insert(Match(id=None, task_id=1, item_id=f"i{i}",
                                       title=f"T{i}", price=i, url=f"u{i}",
                                       image=None, created_at=float(i)))
        ids.append(mid)
    return ids


def test_list_matches_empty_returns_empty_list():
    app, hub, _, _ = _build_app()
    client = TestClient(app)
    r = client.get("/matches")
    assert r.status_code == 200
    assert r.json() == []


def test_list_matches_returns_all_in_id_order():
    app, hub, match_repo, _ = _build_app()
    _seed_matches(match_repo, 3)
    client = TestClient(app)
    r = client.get("/matches")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 3
    # id 升序
    eids = [m["event_id"] for m in data]
    assert eids == sorted(eids)
    assert data[0]["item_id"] == "i0"
    assert data[0]["title"] == "T0"
    assert data[0]["price"] == 0
    assert data[0]["url"] == "u0"


def test_list_matches_since_filters_lower_ids():
    app, hub, match_repo, _ = _build_app()
    ids = _seed_matches(match_repo, 3)   # e.g. [1,2,3]
    since = ids[0]
    client = TestClient(app)
    r = client.get(f"/matches?since={since}")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert all(m["event_id"] > since for m in data)


def test_list_matches_limit_caps_count():
    app, hub, match_repo, _ = _build_app()
    _seed_matches(match_repo, 5)
    client = TestClient(app)
    r = client.get("/matches?limit=2")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_list_matches_limit_zero_clamped_to_one():
    app, hub, match_repo, _ = _build_app()
    _seed_matches(match_repo, 3)
    client = TestClient(app)
    r = client.get("/matches?limit=0")
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_list_matches_limit_huge_capped_upper_bound():
    app, hub, match_repo, _ = _build_app()
    _seed_matches(match_repo, 3)
    client = TestClient(app)
    r = client.get("/matches?limit=99999")
    assert r.status_code == 200
    assert len(r.json()) == 3   # cap 是上界，实际只有 3 条


def test_list_matches_negative_since_treated_as_zero():
    app, hub, match_repo, _ = _build_app()
    _seed_matches(match_repo, 2)
    client = TestClient(app)
    r = client.get("/matches?since=-5")
    assert r.status_code == 200
    assert len(r.json()) == 2


def _build_app_with_health(source_name="default"):
    """与 _build_app 相同，但额外返回 health_repo 供健康测试播种。"""
    conn = get_connection(":memory:")
    task_repo = TaskRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    hub = PushHub(match_repo=match_repo)
    app = create_app(task_repo=task_repo, match_repo=match_repo,
                     health_repo=health_repo, push_hub=hub,
                     source_name=source_name)
    return app, hub, match_repo, task_repo, health_repo


def test_health_returns_ok_when_no_record():
    app, _, _, _, _ = _build_app_with_health()
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "default"
    assert body["state"] == "ok"
    assert body["detail"] == ""


def test_health_returns_recorded_state_and_detail():
    app, _, _, _, health_repo = _build_app_with_health()
    health_repo.record("default", Health(state="captcha",
                                         detail="not logged in"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "captcha"
    assert body["detail"] == "not logged in"


def test_health_reflects_latest_record_overwriting_previous():
    app, _, _, _, health_repo = _build_app_with_health()
    health_repo.record("default", Health(state="down", detail="boom"))
    health_repo.record("default", Health(state="ok"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.json()["state"] == "ok"


def test_health_uses_configured_source_name_isolated():
    """配 source_name=xianyu；在 default 下记 down 不应影响 xianyu 源查询。"""
    app, _, _, _, health_repo = _build_app_with_health(source_name="xianyu")
    health_repo.record("default", Health(state="down", detail="other source"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "xianyu"
    assert body["state"] == "ok"   # xianyu 源无记录 → ok
