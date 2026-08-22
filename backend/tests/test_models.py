from xianyu_monitor.models import Task, Item, Match


def test_task_defaults():
    t = Task(keyword="EOS R6")
    assert t.keyword == "EOS R6"
    assert t.price_min is None
    assert t.price_max is None
    assert t.exclude_words == []
    assert t.enabled is True
    assert t.id is None


def test_task_with_all_fields():
    t = Task(keyword="EOS R6", price_min=8000, price_max=12000,
             exclude_words=["回收", "求购"], enabled=False, id=7)
    assert t.price_min == 8000
    assert t.price_max == 12000
    assert t.exclude_words == ["回收", "求购"]
    assert t.enabled is False
    assert t.id == 7


def test_item_required_and_optional():
    i = Item(id="a1", title="EOS R6", price=9000, url="https://x/a1")
    assert i.image is None
    i2 = Item(id="a1", title="EOS R6", price=9000, url="https://x/a1", image="https://x/img")
    assert i2.image == "https://x/img"


def test_match_defaults():
    m = Match(task_id=1, item_id="a1", title="EOS R6", price=9000, url="https://x/a1")
    assert m.id is None
    assert m.image is None
    assert m.created_at == 0.0


from xianyu_monitor.models import Health


def test_health_defaults():
    h = Health()
    assert h.state == "ok"
    assert h.detail == ""


def test_health_states():
    assert Health(state="rate_limited").state == "rate_limited"
    assert Health(state="captcha", detail="need login").detail == "need login"
    assert Health(state="down").state == "down"
