import sqlite3

from xianyu_monitor.models import Task
from xianyu_monitor.store import get_connection, TaskRepo


def _taskrepo() -> tuple[sqlite3.Connection, TaskRepo]:
    conn = get_connection(":memory:")
    return conn, TaskRepo(conn)


def test_task_insert_and_list_enabled():
    conn, repo = _taskrepo()
    tid = repo.upsert(Task(keyword="EOS R6", price_min=8000, price_max=12000,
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


def test_task_disable_then_not_listed():
    conn, repo = _taskrepo()
    tid = repo.upsert(Task(keyword="EOS R6"))
    repo.set_enabled(tid, False)
    assert repo.list_enabled() == []


def test_task_update_existing():
    conn, repo = _taskrepo()
    tid = repo.upsert(Task(keyword="EOS R6"))
    repo.upsert(Task(keyword="EOS R6", price_min=8000, id=tid))
    enabled = repo.list_enabled()
    assert len(enabled) == 1
    assert enabled[0].price_min == 8000


def test_task_delete():
    conn, repo = _taskrepo()
    tid = repo.upsert(Task(keyword="EOS R6"))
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
from xianyu_monitor.store import MatchRepo


def _matchrepo() -> tuple[sqlite3.Connection, MatchRepo]:
    conn = get_connection(":memory:")
    return conn, MatchRepo(conn)


def test_match_insert_returns_id():
    conn, repo = _matchrepo()
    mid = repo.insert(Match(task_id=1, item_id="a1", title="EOS R6", price=9000, url="u"))
    assert mid > 0


def test_match_list_since_filters_by_id():
    conn, repo = _matchrepo()
    m1 = repo.insert(Match(task_id=1, item_id="a1", title="t1", price=1, url="u1"))
    m2 = repo.insert(Match(task_id=1, item_id="a2", title="t2", price=2, url="u2"))
    all_rows = repo.list_since(0)
    assert [r.id for r in all_rows] == [m1, m2]
    after_m1 = repo.list_since(m1)
    assert [r.id for r in after_m1] == [m2]
    after_m2 = repo.list_since(m2)
    assert after_m2 == []


def test_match_persists_fields():
    conn, repo = _matchrepo()
    mid = repo.insert(Match(task_id=3, item_id="a9", title="T", price=500,
                            url="https://x/a9", image="https://x/img"))
    rows = repo.list_since(0)
    r = rows[0]
    assert r.id == mid
    assert r.task_id == 3
    assert r.item_id == "a9"
    assert r.price == 500
    assert r.image == "https://x/img"
    assert r.created_at > 0
