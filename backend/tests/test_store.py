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
