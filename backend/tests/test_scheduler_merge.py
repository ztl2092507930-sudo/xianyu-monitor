import asyncio

from xianyu_monitor.config import Settings
from xianyu_monitor.models import Health, Item, Task
from xianyu_monitor.scanner import Scanner, _build_scan_units, ScanUnit
from xianyu_monitor.sources.fake import FakeItemSource
from xianyu_monitor.store import get_connection, TaskRepo, SeenRepo, MatchRepo, UsersRepo


class CountingSource:
    def __init__(self, inner):
        self.inner = inner
        self.search_count = 0
        self.search_args = []

    def search(self, keyword: str, *, sort: str = "newest") -> list[Item]:
        self.search_count += 1
        self.search_args.append((keyword, sort))
        return self.inner.search(keyword, sort=sort)

    def health_check(self) -> Health:
        return self.inner.health_check()


def _settings():
    return Settings(db_path=":memory:", scan_interval=0.01, task_spacing=0)


def _repos():
    conn = get_connection(":memory:")
    ur = UsersRepo(conn)
    tr = TaskRepo(conn)
    sr = SeenRepo(conn)
    mr = MatchRepo(conn)
    return conn, ur, tr, sr, mr


def _add_user(ur, username: str) -> int:
    u = ur.add(username, role="user")
    return u.id or 0


def test_build_scan_units_groups_by_triplet():
    u1, u2 = 1, 2
    tasks = [
        Task(id=1, owner_id=u1, keyword="K", price_min=100, price_max=200),
        Task(id=2, owner_id=u2, keyword="K", price_min=100, price_max=200),
        Task(id=3, owner_id=u1, keyword="K", price_min=100, price_max=300),
        Task(id=4, owner_id=u1, keyword="Z", price_min=None, price_max=None),
    ]
    units = _build_scan_units(tasks)
    assert len(units) == 3
    by_key = {(u.keyword, u.price_min, u.price_max): u for u in units}
    assert len(by_key[("K", 100, 200)].members) == 2
    assert {m.id for m in by_key[("K", 100, 200)].members} == {1, 2}
    assert len(by_key[("K", 100, 300)].members) == 1
    assert len(by_key[("Z", None, None)].members) == 1


def test_two_tasks_same_triplet_search_called_once():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=12000)

    batches = {"EOS R6": [
        [Item(id="a1", title="EOS R6 相机", price=9000, url="u1")],
    ]}
    src = CountingSource(FakeItemSource(batches))
    sc = Scanner(src, tr, sr, mr, _settings())
    asyncio.run(sc.run_once())

    assert src.search_count == 1


def test_two_tasks_different_price_max_search_called_twice():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=15000)

    batches = {"EOS R6": [
        [Item(id="a1", title="EOS R6 相机", price=9000, url="u1")],
    ]}
    src = CountingSource(FakeItemSource(batches))
    sc = Scanner(src, tr, sr, mr, _settings())
    asyncio.run(sc.run_once())

    assert src.search_count == 2


def test_three_tasks_two_same_one_diff_search_called_twice():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    u3 = _add_user(ur, "carol")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=12000)
    t3 = tr.add(owner_id=u3, keyword="Z6", price_min=5000, price_max=10000)

    batches = {
        "EOS R6": [[Item(id="r1", title="EOS R6", price=9000, url="u")]],
        "Z6": [[Item(id="z1", title="尼康 Z6", price=8000, url="u")]],
    }
    src = CountingSource(FakeItemSource(batches))
    sc = Scanner(src, tr, sr, mr, _settings())
    asyncio.run(sc.run_once())

    assert src.search_count == 2
    keywords_called = {args[0] for args in src.search_args}
    assert keywords_called == {"EOS R6", "Z6"}


def test_same_item_matches_two_tasks_two_rows_in_matchrepo():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=12000)

    batches = {"EOS R6": [
        [Item(id="skip1", title="EOS R6", price=9000, url="u0")],
        [Item(id="a1", title="EOS R6 99新", price=9500, url="u1")],
    ]}
    src = CountingSource(FakeItemSource(batches))
    pushed = []
    sc = Scanner(src, tr, sr, mr, _settings(), on_match=pushed.append)
    asyncio.run(sc.run_once())
    asyncio.run(sc.run_once())

    matches = mr.list()
    assert len(matches) == 2
    owner_ids = {m.owner_id for m in matches}
    task_ids = {m.task_id for m in matches}
    assert owner_ids == {u1, u2}
    assert task_ids == {t1.id, t2.id}
    assert all(m.item_id == "a1" for m in matches)
    assert len(pushed) == 2
    assert {m.owner_id for m in pushed} == {u1, u2}


def test_second_run_no_new_matches_seen_dedupe():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=12000)

    fixed = [Item(id="a1", title="EOS R6 99新", price=9500, url="u1")]
    batches = {"EOS R6": [
        [Item(id="s1", title="EOS R6", price=9000, url="u0")],
        fixed,
        fixed,
        fixed,
    ]}
    src = CountingSource(FakeItemSource(batches))
    sc = Scanner(src, tr, sr, mr, _settings())
    asyncio.run(sc.run_once())
    asyncio.run(sc.run_once())
    count_after_two = len(mr.list())
    assert count_after_two == 2

    asyncio.run(sc.run_once())
    asyncio.run(sc.run_once())
    count_after_four = len(mr.list())
    assert count_after_four == 2


def test_disabled_task_not_in_scanunit_members():
    conn, ur, tr, sr, mr = _repos()
    u1 = _add_user(ur, "alice")
    u2 = _add_user(ur, "bob")
    u3 = _add_user(ur, "carol")
    t1 = tr.add(owner_id=u1, keyword="EOS R6", price_min=8000, price_max=12000)
    t2 = tr.add(owner_id=u2, keyword="EOS R6", price_min=8000, price_max=12000)
    t3 = tr.add(owner_id=u3, keyword="EOS R6", price_min=8000, price_max=12000, enabled=False)

    enabled_tasks = tr.list_enabled()
    assert len(enabled_tasks) == 2
    units = _build_scan_units(enabled_tasks)
    assert len(units) == 1
    assert len(units[0].members) == 2
    member_ids = {m.id for m in units[0].members}
    assert t3.id not in member_ids
    assert member_ids == {t1.id, t2.id}
