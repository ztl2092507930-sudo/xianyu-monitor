import asyncio

from xianyu_monitor.config import Settings
from xianyu_monitor.models import Health, Item, Task
from xianyu_monitor.scanner import Scanner
from xianyu_monitor.store import get_connection, TaskRepo, SeenRepo, MatchRepo, HealthRepo, UsersRepo


def _settings(fail_threshold=2, empty_streak_threshold=2):
    return Settings(db_path=":memory:", scan_interval=0.01, task_spacing=0,
                     fail_threshold=fail_threshold,
                     empty_streak_threshold=empty_streak_threshold)


def _repos():
    conn = get_connection(":memory:")
    ur = UsersRepo(conn)
    u = ur.add("health_user", role="admin")
    uid = u.id or 0
    return conn, TaskRepo(conn), SeenRepo(conn), MatchRepo(conn), HealthRepo(conn), uid


def _task(tr, uid):
    tr.upsert(Task(owner_id=uid, keyword="EOS R6", price_min=1, price_max=999999))


class RaisingSource:
    def search(self, keyword, *, sort="newest"):
        raise RuntimeError("boom")

    def health_check(self):
        return Health(state="down", detail="boom")


class EmptySource:
    def search(self, keyword, *, sort="newest"):
        return []

    def health_check(self):
        return Health(state="captcha", detail="not logged in")


class ResumeSource:
    """empty 直到 health_check 被调用一次，之后 search 返回一个 item。"""
    def __init__(self):
        self.checked = False

    def search(self, keyword, *, sort="newest"):
        if not self.checked:
            return []
        return [Item(id="a1", title="EOS R6", price=9000, url="u")]

    def health_check(self):
        self.checked = True
        return Health(state="ok")


def test_search_exception_alerts_at_threshold():
    conn, tr, sr, mr, hr, uid = _repos(); _task(tr, uid); s = _settings()
    events = []
    sc = Scanner(RaisingSource(), tr, sr, mr, s, health_repo=hr,
                 on_health=events.append, source_name="xianyu")
    asyncio.run(sc.run_once())   # fail #1
    asyncio.run(sc.run_once())   # fail #2 -> threshold -> stop
    assert sc._source_stopped is True
    assert any(h.state == "down" for h in events)
    assert hr.get("xianyu").state == "down"


def test_search_exception_below_threshold_keeps_running():
    conn, tr, sr, mr, hr, uid = _repos(); _task(tr, uid)
    s = _settings(fail_threshold=5, empty_streak_threshold=99)
    events = []
    sc = Scanner(RaisingSource(), tr, sr, mr, s, health_repo=hr,
                 on_health=events.append, source_name="xianyu")
    asyncio.run(sc.run_once())
    assert sc._source_stopped is False
    assert sc._fail_count == 1
    assert hr.get("xianyu").state == "down"


def test_empty_streak_triggers_health_check_and_stops_on_captcha():
    conn, tr, sr, mr, hr, uid = _repos(); _task(tr, uid); s = _settings()
    events = []
    sc = Scanner(EmptySource(), tr, sr, mr, s, health_repo=hr,
                 on_health=events.append, source_name="xianyu")
    asyncio.run(sc.run_once())   # empty streak 1
    asyncio.run(sc.run_once())   # empty streak 2 -> health_check -> captcha -> stop
    assert sc._source_stopped is True
    assert any(h.state == "captcha" for h in events)


def test_recovery_after_stop_resumes_and_pushes():
    conn, tr, sr, mr, hr, uid = _repos(); _task(tr, uid); s = _settings()
    pushed, events = [], []
    src = ResumeSource()
    sc = Scanner(src, tr, sr, mr, s, on_match=pushed.append,
                 health_repo=hr, on_health=events.append, source_name="xianyu")
    asyncio.run(sc.run_once())   # empty streak 1
    asyncio.run(sc.run_once())   # streak 2 -> health_check ok -> checked=True, streak reset
    asyncio.run(sc.run_once())   # search returns a1 -> push
    assert any(m.item_id == "a1" for m in pushed)
