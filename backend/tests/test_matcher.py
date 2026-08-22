from xianyu_monitor.models import Item, Task
from xianyu_monitor.matcher import match


def _task(**kw):
    base = dict(keyword="EOS R6")
    base.update(kw)
    return Task(**base)


def _item(title="EOS R6 套机", price=9000, item_id="a1"):
    return Item(id=item_id, title=title, price=price, url="u")


def test_keyword_match():
    assert match(_item(), _task()) is True


def test_keyword_miss():
    assert match(_item(title="尼康 Z6"), _task()) is False


def test_keyword_case_insensitive():
    assert match(_item(title="eos r6 机身"), _task(keyword="EOS R6")) is True


def test_price_below_min_rejected():
    assert match(_item(price=7000), _task(price_min=8000)) is False


def test_price_at_min_accepted():
    assert match(_item(price=8000), _task(price_min=8000)) is True


def test_price_above_max_rejected():
    assert match(_item(price=13000), _task(price_max=12000)) is False


def test_price_at_max_accepted():
    assert match(_item(price=12000), _task(price_max=12000)) is True


def test_exclude_word_rejects():
    assert match(_item(title="EOS R6 回收"), _task(exclude_words=["回收"])) is False


def test_exclude_case_insensitive():
    assert match(_item(title="EOS R6 求购"), _task(exclude_words=["求购"])) is False


def test_no_exclude_words_passes():
    assert match(_item(), _task(exclude_words=[])) is True
