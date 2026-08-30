import sqlite3

from xianyu_monitor.models import Task
from xianyu_monitor.store import get_connection, TaskRepo, UsersRepo


def _ensure_user(conn: sqlite3.Connection, username: str = "testuser", role: str = "admin") -> int:
    users = UsersRepo(conn)
    existing = users.get_by_username(username)
    if existing is not None and existing.id is not None:
        return existing.id
    u = users.add(username, role=role)
    return u.id or 0


def _taskrepo() -> tuple[sqlite3.Connection, TaskRepo, int]:
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    return conn, TaskRepo(conn), uid


def test_task_insert_and_list_enabled():
    conn, repo, uid = _taskrepo()
    tid = repo.upsert(Task(owner_id=uid, keyword="EOS R6", price_min=8000, price_max=12000,
                           exclude_words=["回收"]))
    assert tid > 0
    enabled = repo.list_enabled()
    assert len(enabled) == 1
    t = enabled[0]
    assert t.id == tid
    assert t.keyword == "EOS R6"
    assert t.price_min == 8000
    assert t.price_max == 12000
    assert t.exclude_words == ["回收"]
    assert t.enabled is True
    assert t.owner_id == uid


def test_task_disable_then_not_listed():
    conn, repo, uid = _taskrepo()
    tid = repo.upsert(Task(owner_id=uid, keyword="EOS R6"))
    repo.set_enabled(tid, False)
    assert repo.list_enabled() == []


def test_task_update_existing():
    conn, repo, uid = _taskrepo()
    tid = repo.upsert(Task(owner_id=uid, keyword="EOS R6"))
    repo.upsert(Task(owner_id=uid, keyword="EOS R6", price_min=8000, id=tid))
    enabled = repo.list_enabled()
    assert len(enabled) == 1
    assert enabled[0].price_min == 8000


def test_task_delete():
    conn, repo, uid = _taskrepo()
    tid = repo.upsert(Task(owner_id=uid, keyword="EOS R6"))
    repo.delete(tid)
    assert repo.list_enabled() == []


from xianyu_monitor.store import SeenRepo


def _seenrepo() -> tuple[sqlite3.Connection, SeenRepo]:
    conn = get_connection(":memory:")
    return conn, SeenRepo(conn)


def test_seen_is_new_then_false():
    conn, repo = _seenrepo()
    assert repo.is_new("a1") is True
    assert repo.is_new("a1") is False


def test_seen_different_ids_independent():
    conn, repo = _seenrepo()
    assert repo.is_new("a1") is True
    assert repo.is_new("a2") is True
    assert repo.is_new("a1") is False


def test_seen_is_empty():
    conn, repo = _seenrepo()
    assert repo.is_empty() is True
    repo.is_new("a1")
    assert repo.is_empty() is False


from xianyu_monitor.models import Match
from xianyu_monitor.store import MatchRepo, TasksRepo


def _matchrepo() -> tuple[sqlite3.Connection, MatchRepo, int, int]:
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    tr = TasksRepo(conn)
    t = tr.add(owner_id=uid, keyword="k")
    task_id = t.id or 0
    return conn, MatchRepo(conn), uid, task_id


def test_match_insert_returns_id():
    conn, repo, uid, task_id = _matchrepo()
    mid = repo.insert(Match(owner_id=uid, task_id=task_id, item_id="a1",
                            title="EOS R6", price=9000, url="u"))
    assert mid > 0


def test_match_list_since_filters_by_id():
    conn, repo, uid, task_id = _matchrepo()
    m1 = repo.insert(Match(owner_id=uid, task_id=task_id, item_id="a1",
                           title="t1", price=1, url="u1"))
    m2 = repo.insert(Match(owner_id=uid, task_id=task_id, item_id="a2",
                           title="t2", price=2, url="u2"))
    all_rows = repo.list_since(0)
    assert [r.id for r in all_rows] == [m1, m2]
    after_m1 = repo.list_since(m1)
    assert [r.id for r in after_m1] == [m2]
    after_m2 = repo.list_since(m2)
    assert after_m2 == []


def test_match_persists_fields():
    conn, repo, uid, task_id = _matchrepo()
    mid = repo.insert(Match(owner_id=uid, task_id=task_id, item_id="a9", title="T", price=500,
                            url="https://x/a9", image="https://x/img"))
    rows = repo.list_since(0)
    r = rows[0]
    assert r.id == mid
    assert r.task_id == task_id
    assert r.item_id == "a9"
    assert r.price == 500
    assert r.image == "https://x/img"
    assert r.created_at > 0
    assert r.owner_id == uid


from xianyu_monitor.models import Health
from xianyu_monitor.store import HealthRepo


def _healthrepo():
    conn = get_connection(":memory:")
    return conn, HealthRepo(conn)


def test_health_get_unknown_returns_ok():
    conn, repo = _healthrepo()
    assert repo.get("xianyu") == Health(state="ok")


def test_health_record_then_get():
    conn, repo = _healthrepo()
    repo.record("xianyu", Health(state="down", detail="boom"), fail_count=2)
    h = repo.get("xianyu")
    assert h.state == "down"
    assert h.detail == "boom"


def test_health_record_upserts():
    conn, repo = _healthrepo()
    repo.record("xianyu", Health(state="down"), fail_count=1)
    repo.record("xianyu", Health(state="ok"), fail_count=0)
    assert repo.get("xianyu").state == "ok"


def test_health_inc_fail_counts():
    conn, repo = _healthrepo()
    assert repo.inc_fail("xianyu", "down", "e1") == 1
    assert repo.inc_fail("xianyu", "down", "e2") == 2
    assert repo.inc_fail("xianyu", "down", "e3") == 3
    h = repo.get("xianyu")
    assert h.state == "down"
    assert h.detail == "e3"


# ======================================================================
# NEW TESTS - UsersRepo / LastAdminError / TasksRepo new API / MatchRepo new API
# ======================================================================

import pytest
from xianyu_monitor.store import LastAdminError
from xianyu_monitor.models import UserCreate, UserUpdate


def _usersrepo() -> tuple[sqlite3.Connection, UsersRepo]:
    conn = get_connection(":memory:")
    return conn, UsersRepo(conn)


def test_users_add_returns_user_object():
    conn, repo = _usersrepo()
    u = repo.add("alice")
    assert u.username == "alice"
    assert u.role == "user"
    assert u.id is not None and u.id > 0
    assert u.created_at > 0


def test_users_add_admin_role():
    conn, repo = _usersrepo()
    u = repo.add("boss", role="admin")
    assert u.role == "admin"


def test_users_add_invalid_role_raises_valueerror():
    conn, repo = _usersrepo()
    with pytest.raises(ValueError):
        repo.add("x", role="superman")


def test_users_add_duplicate_returns_existing():
    conn, repo = _usersrepo()
    u1 = repo.add("dup")
    u2 = repo.add("dup")
    assert u1.id == u2.id


def test_users_get_by_id():
    conn, repo = _usersrepo()
    u = repo.add("getter")
    fetched = repo.get(u.id)
    assert fetched is not None
    assert fetched.username == "getter"


def test_users_get_missing_returns_none():
    conn, repo = _usersrepo()
    assert repo.get(9999) is None


def test_users_get_by_username():
    conn, repo = _usersrepo()
    repo.add("carol")
    fetched = repo.get_by_username("carol")
    assert fetched is not None
    assert fetched.username == "carol"


def test_users_exists():
    conn, repo = _usersrepo()
    repo.add("dave")
    assert repo.exists("dave") is True
    assert repo.exists("nope") is False


def test_users_list_returns_user_objects():
    conn, repo = _usersrepo()
    repo.add("u1")
    repo.add("u2", role="admin")
    all_u = repo.list()
    assert len(all_u) == 2
    assert {u.username for u in all_u} == {"u1", "u2"}


def test_users_list_task_count():
    conn, repo = _usersrepo()
    u = repo.add("tasker")
    assert u.id is not None
    tr = TasksRepo(conn)
    tr.add(owner_id=u.id, keyword="k1")
    tr.add(owner_id=u.id, keyword="k2")
    all_u = repo.list(task_count=True)
    target = [x for x in all_u if x.username == "tasker"][0]
    assert target.task_count == 2


def test_users_count_admins():
    conn, repo = _usersrepo()
    assert repo.count_admins() == 0
    repo.add("a1", role="admin")
    repo.add("u1", role="user")
    assert repo.count_admins() == 1
    repo.add("a2", role="admin")
    assert repo.count_admins() == 2


def test_users_is_last_admin_true_for_only_admin():
    conn, repo = _usersrepo()
    a = repo.add("onlyadmin", role="admin")
    repo.add("u", role="user")
    assert a.id is not None
    assert repo.is_last_admin(a.id) is True


def test_users_is_last_admin_false_when_multiple_admins():
    conn, repo = _usersrepo()
    a1 = repo.add("a1", role="admin")
    a2 = repo.add("a2", role="admin")
    assert a1.id is not None and a2.id is not None
    assert repo.is_last_admin(a1.id) is False
    assert repo.is_last_admin(a2.id) is False


def test_users_is_last_admin_false_for_non_admin():
    conn, repo = _usersrepo()
    repo.add("admin", role="admin")
    u = repo.add("u", role="user")
    assert u.id is not None
    assert repo.is_last_admin(u.id) is False


def test_users_set_role_promote():
    conn, repo = _usersrepo()
    a = repo.add("first", role="admin")
    u = repo.add("promote_me", role="user")
    assert u.id is not None
    updated = repo.set_role(u.id, "admin")
    assert updated.role == "admin"
    assert repo.count_admins() == 2


def test_users_set_role_demote_ok_when_multiple_admins():
    conn, repo = _usersrepo()
    a1 = repo.add("a1", role="admin")
    a2 = repo.add("a2", role="admin")
    assert a2.id is not None
    repo.set_role(a2.id, "user")
    assert repo.count_admins() == 1


def test_users_set_role_demote_last_admin_raises():
    conn, repo = _usersrepo()
    a = repo.add("only_admin", role="admin")
    assert a.id is not None
    with pytest.raises(LastAdminError):
        repo.set_role(a.id, "user")


def test_users_delete_last_admin_raises():
    conn, repo = _usersrepo()
    a = repo.add("only_admin", role="admin")
    assert a.id is not None
    with pytest.raises(LastAdminError):
        repo.delete(a.id)


def test_users_delete_user_ok():
    conn, repo = _usersrepo()
    repo.add("admin", role="admin")
    u = repo.add("goner", role="user")
    assert u.id is not None
    assert repo.delete(u.id) is True
    assert repo.get_by_username("goner") is None


def test_users_delete_missing_returns_false():
    conn, repo = _usersrepo()
    repo.add("admin", role="admin")
    assert repo.delete(9999) is False


def test_users_update_username():
    conn, repo = _usersrepo()
    u = repo.add("oldname")
    assert u.id is not None
    updated = repo.update_username(u.id, "newname")
    assert updated.username == "newname"
    assert repo.get_by_username("oldname") is None
    assert repo.get_by_username("newname") is not None


def test_users_update_username_conflict_raises_valueerror():
    conn, repo = _usersrepo()
    repo.add("existing")
    u = repo.add("will_rename")
    assert u.id is not None
    with pytest.raises(ValueError):
        repo.update_username(u.id, "existing")


# ---- TasksRepo new API: add / update / get / list_all(owner_id) ----

def test_tasksrepo_add_returns_task_with_owner_id():
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    tr = TasksRepo(conn)
    t = tr.add(owner_id=uid, keyword="K", price_min=100,
                price_max=200, exclude_words=["x"], enabled=False)
    assert t.id is not None
    assert t.owner_id == uid
    assert t.keyword == "K"
    assert t.price_min == 100
    assert t.price_max == 200
    assert t.exclude_words == ["x"]
    assert t.enabled is False
    assert t.created_at > 0
    assert t.updated_at > 0


def test_tasksrepo_update_modifies_fields():
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    tr = TasksRepo(conn)
    t = tr.add(owner_id=uid, keyword="K")
    assert t.id is not None
    updated = tr.update(t.id, keyword="K2", price_min=5)
    assert updated.keyword == "K2"
    assert updated.price_min == 5
    assert updated.updated_at >= t.updated_at


def test_tasksrepo_get_returns_none_when_missing():
    conn = get_connection(":memory:")
    tr = TasksRepo(conn)
    assert tr.get(9999) is None


def test_tasksrepo_list_all_filter_by_owner_id():
    conn = get_connection(":memory:")
    u1 = _ensure_user(conn, "u1")
    u2 = _ensure_user(conn, "u2")
    tr = TasksRepo(conn)
    tr.add(owner_id=u1, keyword="k1")
    tr.add(owner_id=u2, keyword="k2")
    tr.add(owner_id=u1, keyword="k3")
    u1_tasks = tr.list_all(owner_id=u1)
    assert {t.keyword for t in u1_tasks} == {"k1", "k3"}


# ---- MatchRepo new API: record / list ----

def test_matchrepo_record_returns_matchedevent():
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    tr = TasksRepo(conn)
    task = tr.add(owner_id=uid, keyword="k")
    mr = MatchRepo(conn)
    assert task.id is not None
    ev = mr.record(owner_id=uid, task_id=task.id, item_id="ii",
                   title="T", price=10, url="u", image="img")
    assert ev is not None
    assert ev.event_id == ev.id
    assert ev.owner_id == uid
    assert ev.task_id == task.id
    assert ev.item_id == "ii"
    assert ev.image == "img"


def test_matchrepo_list_filter_owner_id_and_task_id():
    conn = get_connection(":memory:")
    u1 = _ensure_user(conn, "u1")
    u2 = _ensure_user(conn, "u2")
    tr = TasksRepo(conn)
    t1 = tr.add(owner_id=u1, keyword="k1")
    t2 = tr.add(owner_id=u2, keyword="k2")
    mr = MatchRepo(conn)
    assert t1.id is not None and t2.id is not None
    mr.record(owner_id=u1, task_id=t1.id, item_id="a", title="t", price=1, url="u")
    mr.record(owner_id=u2, task_id=t2.id, item_id="b", title="t", price=1, url="u")
    all_rows = mr.list()
    assert len(all_rows) == 2
    u1_rows = mr.list(owner_id=u1)
    assert len(u1_rows) == 1
    assert u1_rows[0].item_id == "a"
    t2_rows = mr.list(task_id=t2.id)
    assert len(t2_rows) == 1
    assert t2_rows[0].item_id == "b"


# ---- UserCreate / UserUpdate pydantic validator tests ----

def test_user_create_role_validator_accepts_admin_user():
    uc1 = UserCreate(username="a", role="admin")
    assert uc1.role == "admin"
    uc2 = UserCreate(username="b", role="user")
    assert uc2.role == "user"


def test_user_create_role_defaults_to_user():
    uc = UserCreate(username="a")
    assert uc.role == "user"


def test_user_create_role_rejects_invalid():
    with pytest.raises(ValueError):
        UserCreate(username="a", role="root")


def test_user_create_role_case_insensitive():
    uc = UserCreate(username="a", role="ADMIN")
    assert uc.role == "admin"


def test_user_update_role_validator():
    uu = UserUpdate(role="admin")
    assert uu.role == "admin"
    with pytest.raises(ValueError):
        UserUpdate(role="bad")
    uu_none = UserUpdate(role=None)
    assert uu_none.role is None


# ---- SessionsRepo helper wrapper ----

from xianyu_monitor.store import SessionsRepo


def test_sessionsrepo_user_id_for_token_wraps_user_id_for_valid_token():
    conn = get_connection(":memory:")
    uid = _ensure_user(conn)
    sr = SessionsRepo(conn)
    sr.insert("tok123", uid, 3600)
    assert sr.user_id_for_token("tok123") == uid
    assert sr.user_id_for_token("badtok") is None
