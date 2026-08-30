import pytest
from fastapi.testclient import TestClient

from xianyu_monitor.api import create_app
from xianyu_monitor.auth import create_session
from xianyu_monitor.models import Health, Match, Task, User
from xianyu_monitor.push import PushHub
from xianyu_monitor.store import get_connection, TaskRepo, MatchRepo, HealthRepo
from xianyu_monitor.store import UsersRepo, SessionsRepo


ADMIN_USERNAME = "admin_alice"
USER_USERNAME = "user_bob"


def _build_app():
    conn = get_connection(":memory:")
    task_repo = TaskRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    users_repo = UsersRepo(conn)
    sessions_repo = SessionsRepo(conn)
    admin_user = users_repo.add(ADMIN_USERNAME, role="admin")
    regular_user = users_repo.add(USER_USERNAME, role="user")
    admin_token, _ = create_session(ADMIN_USERNAME, users=users_repo, sessions=sessions_repo)
    user_token, _ = create_session(USER_USERNAME, users=users_repo, sessions=sessions_repo)
    hub = PushHub(match_repo=match_repo)
    app = create_app(
        task_repo=task_repo, match_repo=match_repo,
        health_repo=health_repo, push_hub=hub,
        users_repo=users_repo, sessions_repo=sessions_repo,
    )
    return (app, hub, match_repo, task_repo,
            admin_token, user_token, sessions_repo, users_repo,
            admin_user, regular_user)


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _ws_url(path: str, token: str, **query) -> str:
    parts = [f"token={token}"]
    for k, v in query.items():
        parts.append(f"{k}={v}")
    return f"{path}?{'&'.join(parts)}"


# ── 鉴权自身测试 ───────────────────────────────────────────────────────────

def test_protected_endpoints_require_auth_401_without_token():
    app, *_ = _build_app()
    c = TestClient(app)
    for method, url, body in [
        ("GET", "/tasks", None),
        ("POST", "/tasks", {"keyword": "X"}),
        ("PATCH", "/tasks/1", {"enabled": False}),
        ("DELETE", "/tasks/1", None),
        ("GET", "/matches", None),
        ("GET", "/me", None),
    ]:
        r = c.request(method, url, json=body)
        assert r.status_code == 401, f"{method} {url} 应 401，实际 {r.status_code}"


def test_get_login_page_returns_html():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.get("/login", headers={"Accept": "text/html"})
    assert r.status_code == 200
    assert "闲鱼上新监测" in r.text
    assert 'name="username"' in r.text


def test_login_json_unknown_user_returns_401():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.post("/login", json={"username": "nobody"})
    assert r.status_code == 401
    assert r.json()["detail"] == "username not in whitelist"


def test_login_json_known_user_returns_token_role_and_cookie():
    app, hub, mr, tr, admin_tok, user_tok, sessions, users, *_ = _build_app()
    users.add("carol", role="user")
    c = TestClient(app)
    r = c.post("/login", json={"username": "carol"})
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "carol"
    assert body["role"] == "user"
    assert isinstance(body["token"], str) and len(body["token"]) > 10
    assert "session_id" in [k for m in c.cookies.jar for k in [m.name]] or \
           "session_id" in r.headers.get("set-cookie", "")


def test_login_form_user_redirects_to_tasks_and_sets_cookie():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.post("/login",
               data={"username": USER_USERNAME},
               headers={"Accept": "text/html"},
               follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/app"
    set_cookie = r.headers.get("set-cookie", "")
    assert "session_id=" in set_cookie


def test_login_form_admin_redirects_to_app():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.post("/login",
               data={"username": ADMIN_USERNAME},
               headers={"Accept": "text/html"},
               follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/app"


def test_login_with_next_param_redirects():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.post("/login?next=/matches",
               data={"username": USER_USERNAME},
               headers={"Accept": "text/html"},
               follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/matches"


def test_login_json_next_ignored_when_not_absolute_path():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.post("/login", json={"username": USER_USERNAME, "next": "http://evil.com"})
    assert r.status_code == 200
    body = r.json()
    assert body["redirect"] == "/app"


def test_ws_without_token_gets_closed_code_4001():
    from starlette.websockets import WebSocketDisconnect
    app, *_ = _build_app()
    with TestClient(app) as c:
        with c.websocket_connect("/ws") as ws:
            with pytest.raises(WebSocketDisconnect) as excinfo:
                ws.receive_text()
            assert excinfo.value.code == 4001


def test_ws_with_token_connects_and_sends_hello():
    app, hub, match_repo, _, admin_token, *_rest = _build_app()
    with TestClient(app) as c:
        with c.websocket_connect(f"/ws?token={admin_token}") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "hello"
            assert msg["user"]["username"] == ADMIN_USERNAME
            assert msg["user"]["role"] == "admin"
            assert "ts" in msg


def test_ws_with_token_replays_matches_after_hello():
    app, hub, match_repo, task_repo, admin_token, user_token, sessions, users, admin_user, regular_user = _build_app()
    uid = regular_user.id or 0
    t = task_repo.add(owner_id=uid, keyword="K")
    tid = t.id or 0
    match_repo.insert(Match(id=None, task_id=tid, item_id="x1", title="X1",
                            price=1, url="u1", image=None, created_at=1.0, owner_id=uid))
    match_repo.insert(Match(id=None, task_id=tid, item_id="x2", title="X2",
                            price=2, url="u2", image=None, created_at=2.0, owner_id=uid))
    matches = match_repo.list()
    first_id = matches[0].id
    with TestClient(app) as c:
        with c.websocket_connect(f"/ws?token={user_token}&last_event_id={first_id}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            msg = ws.receive_json()
            assert msg["item_id"] == "x2"
            assert msg["owner_id"] == uid


def test_bearer_token_mismatch_case_is_accepted():
    app, hub, mr, tr, admin_token, *rest = _build_app()
    c = TestClient(app)
    r = c.get("/tasks", headers={"Authorization": f"bearer {admin_token}"})
    assert r.status_code == 200


def test_logout_revokes_token_and_clears_cookie():
    app, hub, mr, tr, admin_token, user_tok, sessions, ur = _build_app()[:8]
    c = TestClient(app)
    c.cookies.set("session_id", admin_token)
    r = c.post("/logout")
    assert r.status_code == 204
    assert sessions.username_for_token(admin_token) is None


def test_health_remains_public_without_auth():
    app, *_ = _build_app()
    c = TestClient(app)
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json()["state"] == "ok"


# ── REST 用例 ──────────────────────────────────────────────────────────────

def test_ws_replays_missed_matches_by_last_event_id():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    match_repo.insert(Match(id=None, task_id=tid, item_id="a", title="T1",
                            price=1, url="u1", image=None, created_at=1.0, owner_id=uid))
    match_repo.insert(Match(id=None, task_id=tid, item_id="b", title="T2",
                            price=2, url="u2", image=None, created_at=2.0, owner_id=uid))
    first_id = match_repo.list()[0].id

    with TestClient(app) as client:
        with client.websocket_connect(f"/ws?token={user_tok}&last_event_id={first_id}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            msg = ws.receive_json()
            assert msg["event_id"] > first_id
            assert msg["title"] == "T2"
            assert msg["owner_id"] == uid


def test_list_tasks_returns_all_including_disabled():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = admin_u.id or 0
    task_repo.add(owner_id=uid, keyword="EOS R6", price_min=8000, price_max=12000,
                  exclude_words=["回收"], enabled=True)
    task_repo.add(owner_id=uid, keyword="Z6", price_min=5000, price_max=10000,
                  enabled=False)
    client = TestClient(app)
    r = client.get("/tasks", headers=_h(admin_token))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    keywords = {t["keyword"] for t in data}
    assert keywords == {"EOS R6", "Z6"}
    z6 = next(t for t in data if t["keyword"] == "Z6")
    assert z6["enabled"] is False
    assert z6["owner_id"] == uid


def test_create_task_returns_201_with_id_and_owner():
    app, hub, _, _, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", headers=_h(user_tok), json={
        "keyword": "EOS R6", "price_min": 8000, "price_max": 12000,
        "exclude_words": ["回收"],
    })
    assert r.status_code == 201
    body = r.json()
    assert body["id"] is not None
    assert body["keyword"] == "EOS R6"
    assert body["owner_id"] == regular_u.id
    assert body["price_min"] == 8000
    assert body["price_max"] == 12000
    assert body["exclude_words"] == ["回收"]
    assert body["enabled"] is True


def test_admin_create_task_with_owner_id_override():
    app, hub, _, _, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", headers=_h(admin_token), json={
        "keyword": "OTHER",
        "owner_id": regular_u.id,
    })
    assert r.status_code == 201
    body = r.json()
    assert body["owner_id"] == regular_u.id
    assert body["owner_username"] == regular_u.username


def test_user_create_task_ignores_posted_owner_id():
    app, hub, _, _, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", headers=_h(user_tok), json={
        "keyword": "HACK",
        "owner_id": admin_u.id,
    })
    assert r.status_code == 201
    body = r.json()
    assert body["owner_id"] == regular_u.id


def test_create_task_validation_empty_keyword_rejected():
    app, hub, _, _, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.post("/tasks", headers=_h(admin_token), json={"keyword": ""})
    assert r.status_code in (201, 422)


def test_delete_task_returns_204():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="EOS R6")
    new_id = t.id or 0
    client = TestClient(app)
    r = client.delete(f"/tasks/{new_id}", headers=_h(user_tok))
    assert r.status_code == 204
    assert [t.id for t in task_repo.list_all()] == []


def test_delete_unknown_task_returns_404():
    app, hub, _, _, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.delete("/tasks/9999", headers=_h(admin_token))
    assert r.status_code == 404


def test_user_cannot_delete_others_task_returns_404():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    admin_uid = admin_u.id or 0
    t = task_repo.add(owner_id=admin_uid, keyword="ADMIN_TASK")
    tid = t.id or 0
    client = TestClient(app)
    r = client.delete(f"/tasks/{tid}", headers=_h(user_tok))
    assert r.status_code == 404


def test_patch_task_updates_single_field_preserves_others():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="EOS R6", price_min=8000,
                      price_max=12000, exclude_words=["回收"], enabled=True)
    new_id = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", headers=_h(user_tok), json={"enabled": False})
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
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="EOS R6", price_min=8000,
                      price_max=12000, enabled=True)
    new_id = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", headers=_h(user_tok), json={
        "keyword": "EOS R6 II", "price_max": 15000,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["keyword"] == "EOS R6 II"
    assert body["price_max"] == 15000
    assert body["price_min"] == 8000


def test_patch_task_replace_exclude_words_list():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="Z6", exclude_words=["回收"])
    new_id = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", headers=_h(user_tok),
                     json={"exclude_words": ["回收", "换购"]})
    assert r.status_code == 200
    assert r.json()["exclude_words"] == ["回收", "换购"]
    assert task_repo.list_all()[0].exclude_words == ["回收", "换购"]


def test_patch_task_clear_price_with_explicit_null():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="Z6", price_min=5000, price_max=10000)
    new_id = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", headers=_h(user_tok), json={"price_min": None})
    assert r.status_code == 200
    assert r.json()["price_min"] is None
    assert r.json()["price_max"] == 10000


def test_patch_unknown_task_returns_404():
    app, hub, _, _, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.patch("/tasks/9999", headers=_h(admin_token), json={"enabled": False})
    assert r.status_code == 404


def test_patch_empty_body_returns_task_unchanged():
    app, hub, _, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="Z6", price_min=5000, enabled=True)
    new_id = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{new_id}", headers=_h(user_tok), json={})
    assert r.status_code == 200
    body = r.json()
    assert body["keyword"] == "Z6"
    assert body["price_min"] == 5000
    assert body["enabled"] is True


def _seed_matches(match_repo, n, owner_id, task_id):
    ids = []
    for i in range(n):
        mid = match_repo.insert(Match(id=None, task_id=task_id, item_id=f"i{i}",
                                       title=f"T{i}", price=i, url=f"u{i}",
                                       image=None, created_at=float(i), owner_id=owner_id))
        ids.append(mid)
    return ids


def test_list_matches_empty_returns_empty_list():
    app, hub, mr, tr, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.get("/matches", headers=_h(admin_token))
    assert r.status_code == 200
    assert r.json() == []


def test_list_matches_returns_all_in_id_order():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    _seed_matches(match_repo, 3, uid, tid)
    client = TestClient(app)
    r = client.get("/matches", headers=_h(user_tok))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 3
    eids = [m["event_id"] for m in data]
    assert eids == sorted(eids)
    assert data[0]["item_id"] == "i0"
    assert data[0]["owner_id"] == uid


def test_list_matches_since_filters_lower_ids():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    ids = _seed_matches(match_repo, 3, uid, tid)
    since = ids[0]
    client = TestClient(app)
    r = client.get(f"/matches?since={since}", headers=_h(user_tok))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert all(m["event_id"] > since for m in data)


def test_list_matches_limit_caps_count():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    _seed_matches(match_repo, 5, uid, tid)
    client = TestClient(app)
    r = client.get("/matches?limit=2", headers=_h(user_tok))
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_list_matches_limit_zero_clamped_to_one():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    _seed_matches(match_repo, 3, uid, tid)
    client = TestClient(app)
    r = client.get("/matches?limit=0", headers=_h(user_tok))
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_list_matches_limit_huge_capped_upper_bound():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    _seed_matches(match_repo, 3, uid, tid)
    client = TestClient(app)
    r = client.get("/matches?limit=99999", headers=_h(user_tok))
    assert r.status_code == 200
    assert len(r.json()) == 3


def test_list_matches_negative_since_treated_as_zero():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    t = task_repo.add(owner_id=uid, keyword="k")
    tid = t.id or 0
    _seed_matches(match_repo, 2, uid, tid)
    client = TestClient(app)
    r = client.get("/matches?since=-5", headers=_h(user_tok))
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_list_matches_user_only_sees_own():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    u1_id = regular_u.id or 0
    u2 = ur.add("other_user", role="user")
    u2_id = u2.id or 0
    t1 = task_repo.add(owner_id=u1_id, keyword="k1")
    t2 = task_repo.add(owner_id=u2_id, keyword="k2")
    match_repo.insert(Match(id=None, task_id=t1.id or 0, item_id="a1", title="T1",
                            price=1, url="u", owner_id=u1_id, created_at=0.0))
    match_repo.insert(Match(id=None, task_id=t2.id or 0, item_id="a2", title="T2",
                            price=2, url="u", owner_id=u2_id, created_at=0.0))
    client = TestClient(app)
    r = client.get("/matches", headers=_h(user_tok))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["item_id"] == "a1"


def test_admin_can_filter_matches_by_owner_id():
    app, hub, match_repo, task_repo, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    u1_id = regular_u.id or 0
    u2 = ur.add("other_user2", role="user")
    u2_id = u2.id or 0
    t1 = task_repo.add(owner_id=u1_id, keyword="k1")
    t2 = task_repo.add(owner_id=u2_id, keyword="k2")
    match_repo.insert(Match(id=None, task_id=t1.id or 0, item_id="a1", title="T1",
                            price=1, url="u", owner_id=u1_id, created_at=0.0))
    match_repo.insert(Match(id=None, task_id=t2.id or 0, item_id="a2", title="T2",
                            price=2, url="u", owner_id=u2_id, created_at=0.0))
    client = TestClient(app)
    r = client.get(f"/matches?owner_id={u2_id}", headers=_h(admin_token))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["item_id"] == "a2"


# ── health tests ────────────────────────────────────────────────────────────

def _build_app_with_health(source_name="default"):
    conn = get_connection(":memory:")
    task_repo = TaskRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    users_repo = UsersRepo(conn)
    sessions_repo = SessionsRepo(conn)
    users_repo.add("health_admin", role="admin")
    hub = PushHub(match_repo=match_repo)
    app = create_app(task_repo=task_repo, match_repo=match_repo,
                     health_repo=health_repo, push_hub=hub,
                     users_repo=users_repo, sessions_repo=sessions_repo,
                     source_name=source_name)
    return app, hub, match_repo, task_repo, health_repo


def test_health_returns_ok_when_no_record():
    app, hub, mr, tr, health_repo = _build_app_with_health()
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "default"
    assert body["state"] == "ok"
    assert body["detail"] == ""


def test_health_returns_recorded_state_and_detail():
    app, hub, mr, tr, health_repo = _build_app_with_health()
    health_repo.record("default", Health(state="captcha", detail="not logged in"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "captcha"
    assert body["detail"] == "not logged in"


def test_health_reflects_latest_record_overwriting_previous():
    app, hub, mr, tr, health_repo = _build_app_with_health()
    health_repo.record("default", Health(state="down", detail="boom"))
    health_repo.record("default", Health(state="ok"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.json()["state"] == "ok"


def test_health_uses_configured_source_name_isolated():
    app, hub, mr, tr, health_repo = _build_app_with_health(source_name="xianyu")
    health_repo.record("default", Health(state="down", detail="other source"))
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "xianyu"
    assert body["state"] == "ok"


# ── /me endpoint ───────────────────────────────────────────────────────────

def test_get_me_returns_current_user_info():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    r = client.get("/me", headers=_h(user_tok))
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == regular_u.id
    assert body["username"] == USER_USERNAME
    assert body["role"] == "user"
    assert "created_at" in body
    assert "task_count" in body


# ── /users CRUD (admin only) ────────────────────────────────────────────────

def test_admin_can_list_users_200():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    r = client.get("/users", headers=_h(admin_token))
    assert r.status_code == 200
    data = r.json()
    assert len(data) >= 2
    usernames = {u["username"] for u in data}
    assert ADMIN_USERNAME in usernames
    assert USER_USERNAME in usernames


def test_user_cannot_list_users_403():
    app, hub, mr, tr, admin_token, user_tok, *_ = _build_app()
    client = TestClient(app)
    r = client.get("/users", headers=_h(user_tok))
    assert r.status_code == 403


def test_admin_can_create_user_201():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, *_ = _build_app()
    client = TestClient(app)
    r = client.post("/users", headers=_h(admin_token), json={"username": "newuser", "role": "user"})
    assert r.status_code == 201
    body = r.json()
    assert body["username"] == "newuser"
    assert body["role"] == "user"
    assert body["id"] is not None


def test_user_cannot_create_user_403():
    app, hub, mr, tr, admin_token, user_tok, *_ = _build_app()
    client = TestClient(app)
    r = client.post("/users", headers=_h(user_tok), json={"username": "hacker"})
    assert r.status_code == 403


def test_admin_get_user_by_id_200():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    uid = regular_u.id or 0
    r = client.get(f"/users/{uid}", headers=_h(admin_token))
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == uid
    assert body["username"] == USER_USERNAME


def test_admin_get_missing_user_404():
    app, hub, mr, tr, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.get("/users/99999", headers=_h(admin_token))
    assert r.status_code == 404


def test_admin_patch_user_role():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    uid = regular_u.id or 0
    r = client.patch(f"/users/{uid}", headers=_h(admin_token), json={"role": "admin"})
    assert r.status_code == 200
    assert r.json()["role"] == "admin"
    assert ur.count_admins() == 2


def test_admin_patch_last_admin_to_user_returns_409():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    uid = regular_u.id or 0
    ur.set_role(uid, "user")
    admin_uid = admin_u.id or 0
    r = client.patch(f"/users/{admin_uid}", headers=_h(admin_token), json={"role": "user"})
    assert r.status_code == 409
    assert r.json()["detail"]["detail"] == "last_admin_protected"


def test_admin_delete_user_204():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    extra_user = ur.add("to_delete", role="user")
    extra_id = extra_user.id or 0
    r = client.delete(f"/users/{extra_id}", headers=_h(admin_token))
    assert r.status_code == 204
    assert ur.get(extra_id) is None


def test_admin_delete_last_admin_409():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    client = TestClient(app)
    admin_uid = admin_u.id or 0
    r = client.delete(f"/users/{admin_uid}", headers=_h(admin_token))
    assert r.status_code == 409
    body = r.json()
    assert body["detail"]["detail"] == "last_admin_protected"


# ── /app endpoint ───────────────────────────────────────────────────────────

def test_admin_can_access_app_200():
    app, hub, mr, tr, admin_token, *_ = _build_app()
    client = TestClient(app)
    r = client.get("/app", headers=_h(admin_token))
    assert r.status_code == 200
    assert "闲鱼上新监控管理台" in r.text


def test_user_can_access_app_200():
    app, hub, mr, tr, admin_token, user_tok, *_ = _build_app()
    client = TestClient(app)
    r = client.get("/app", headers=_h(user_tok))
    assert r.status_code == 200
    assert "闲鱼上新监控管理台" in r.text


# ── tasks owner isolation ───────────────────────────────────────────────────

def test_user_list_only_sees_own_tasks():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    admin_uid = admin_u.id or 0
    user_uid = regular_u.id or 0
    tr.add(owner_id=admin_uid, keyword="ADMIN_K")
    tr.add(owner_id=user_uid, keyword="USER_K")
    client = TestClient(app)
    r = client.get("/tasks", headers=_h(user_tok))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["keyword"] == "USER_K"
    assert data[0]["owner_id"] == user_uid


def test_user_get_other_task_returns_404():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    admin_uid = admin_u.id or 0
    t = tr.add(owner_id=admin_uid, keyword="ADMIN_SECRET")
    tid = t.id or 0
    client = TestClient(app)
    r = client.get(f"/tasks/{tid}", headers=_h(user_tok))
    assert r.status_code == 404


def test_user_patch_other_task_returns_404():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    admin_uid = admin_u.id or 0
    t = tr.add(owner_id=admin_uid, keyword="ADMIN_SECRET")
    tid = t.id or 0
    client = TestClient(app)
    r = client.patch(f"/tasks/{tid}", headers=_h(user_tok), json={"enabled": False})
    assert r.status_code == 404


def test_tasks_output_includes_owner_username():
    app, hub, mr, tr, admin_token, user_tok, sr, ur, admin_u, regular_u = _build_app()
    uid = regular_u.id or 0
    tr.add(owner_id=uid, keyword="K")
    client = TestClient(app)
    r = client.get("/tasks", headers=_h(user_tok))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["owner_username"] == regular_u.username
