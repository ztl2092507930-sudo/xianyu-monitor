import asyncio

from xianyu_monitor.config import Settings
from xianyu_monitor.models import Item, Task, Match
from xianyu_monitor.scanner import Scanner
from xianyu_monitor.sources.fake import FakeItemSource
from xianyu_monitor.store import get_connection, TaskRepo, SeenRepo, MatchRepo, UsersRepo


def _setup(batches, tasks=None):
    conn = get_connection(":memory:")
    tr, sr, mr = TaskRepo(conn), SeenRepo(conn), MatchRepo(conn)
    ur = UsersRepo(conn)
    u = ur.add("scanner_user", role="admin")
    uid = u.id or 0
    if tasks is None:
        tasks = [Task(owner_id=uid, keyword="EOS R6", price_min=8000, price_max=12000, exclude_words=["回收"])]
    for t in tasks:
        if t.owner_id == 0:
            t.owner_id = uid
        tr.upsert(t)
    src = FakeItemSource(batches)
    s = Settings(db_path=":memory:", scan_interval=0.01, task_spacing=0)
    return tr, sr, mr, src, s, uid


def _run(scanner, n):
    for _ in range(n):
        asyncio.run(scanner.run_once())


def test_cold_start_silences_first_batch():
    batches = {"EOS R6": [[Item(id="a1", title="EOS R6", price=9000, url="u")]]}
    tr, sr, mr, src, s, uid = _setup(batches)
    pushed = []
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append)
    _run(sc, 1)
    assert pushed == []
    assert sr.is_new("a1") is False


def test_seen_items_not_repushed():
    batches = {"EOS R6": [[Item(id="a1", title="EOS R6", price=9000, url="u")]]}
    tr, sr, mr, src, s, uid = _setup(batches)
    pushed = []
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append)
    _run(sc, 3)
    assert pushed == []


def test_new_matching_item_pushed_once_and_persisted():
    batches = {"EOS R6": [
        [Item(id="a1", title="EOS R6", price=9000, url="u1")],
        [Item(id="a2", title="EOS R6 99新", price=9500, url="u2")],
    ]}
    tr, sr, mr, src, s, uid = _setup(batches)
    pushed = []
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append)
    _run(sc, 2)
    assert [m.item_id for m in pushed] == ["a2"]
    assert [m.item_id for m in mr.list_since(0)] == ["a2"]
    assert pushed[0].task_id == tr.list_enabled()[0].id
    assert pushed[0].price == 9500
    assert pushed[0].owner_id == uid


def test_exclude_and_price_filter_no_push():
    batches = {"EOS R6": [
        [Item(id="a1", title="EOS R6", price=9000, url="u1")],
        [Item(id="a2", title="EOS R6 回收", price=9000, url="u2"),
         Item(id="a3", title="EOS R6", price=20000, url="u3")],
    ]}
    tr, sr, mr, src, s, uid = _setup(batches)
    pushed = []
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append)
    _run(sc, 2)
    assert pushed == []


def test_multiple_tasks_independent():
    conn = get_connection(":memory:")
    tr, sr, mr = TaskRepo(conn), SeenRepo(conn), MatchRepo(conn)
    ur = UsersRepo(conn)
    u = ur.add("multi_user", role="admin")
    uid = u.id or 0
    batches = {
        "EOS R6": [[Item(id="r1", title="EOS R6", price=9000, url="u")]],
        "Z6": [[Item(id="z1", title="尼康 Z6", price=8000, url="u")]],
    }
    tasks = [
        Task(owner_id=uid, keyword="EOS R6", price_min=8000, price_max=12000),
        Task(owner_id=uid, keyword="Z6", price_min=5000, price_max=10000),
    ]
    for t in tasks:
        tr.upsert(t)
    src = FakeItemSource(batches)
    s = Settings(db_path=":memory:", scan_interval=0.01, task_spacing=0)
    pushed = []
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append)
    _run(sc, 2)
    assert pushed == []


def test_stop_terminates_run_loop():
    batches = {"EOS R6": [[Item(id="a1", title="EOS R6", price=9000, url="u")]]}
    tr, sr, mr, src, s, uid = _setup(batches)
    sc = Scanner(src, tr, sr, mr, s)

    async def driver():
        task = asyncio.create_task(sc.run())
        await asyncio.sleep(0)
        sc.stop()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(driver())


def test_async_on_match_is_awaited():
    batches = {"EOS R6": [
        [Item(id="a1", title="EOS R6", price=9000, url="u1")],
        [Item(id="a2", title="EOS R6 99新", price=9500, url="u2")],
    ]}
    tr, sr, mr, src, s, uid = _setup(batches)
    pushed = []

    async def on_match(m):
        pushed.append(m)

    sc = Scanner(src, tr, sr, mr, s, on_match=on_match)
    _run(sc, 2)
    assert [m.item_id for m in pushed] == ["a2"]
    for m in pushed:
        assert m.owner_id == uid
