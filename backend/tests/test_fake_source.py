from xianyu_monitor.models import Item
from xianyu_monitor.sources.fake import FakeItemSource


def _item(i):
    return Item(id=i, title=f"t{i}", price=100, url=f"u{i}")


def test_returns_batches_in_order():
    src = FakeItemSource({"k": [[_item("a"), _item("b")], [_item("c")]]})
    assert [i.id for i in src.search("k")] == ["a", "b"]
    assert [i.id for i in src.search("k")] == ["c"]


def test_cycles_back_to_first_batch():
    src = FakeItemSource({"k": [[_item("a")], [_item("b")]]})
    src.search("k")
    src.search("k")
    assert [i.id for i in src.search("k")] == ["a"]


def test_unknown_keyword_returns_empty():
    src = FakeItemSource({"k": [[_item("a")]]})
    assert src.search("nope") == []


def test_does_not_mutate_input_batches():
    batch = [_item("a")]
    src = FakeItemSource({"k": [batch]})
    out = src.search("k")
    assert out is not batch
    out.append(_item("x"))
    assert [i.id for i in src.search("k")] == ["a"]


from xianyu_monitor.models import Health
from xianyu_monitor.sources.fake import FakeItemSource


def test_fake_health_check_ok():
    src = FakeItemSource({"k": [[]]})
    assert src.health_check() == Health(state="ok")
