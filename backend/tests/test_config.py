from xianyu_monitor.config import Settings


def test_default_settings():
    s = Settings()
    assert s.scan_interval == 15.0
    assert s.task_spacing == 2.0
    assert s.ws_port == 8000
    assert s.fail_threshold == 5
    assert s.empty_streak_threshold == 3
    assert s.db_path == "xianyu.db"


def test_settings_overridable():
    s = Settings(db_path=":memory:", scan_interval=0.01, task_spacing=0)
    assert s.db_path == ":memory:"
    assert s.scan_interval == 0.01
    assert s.task_spacing == 0
