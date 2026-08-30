from xianyu_monitor.models import Task, Item, Match


def test_task_defaults():
    t = Task(keyword="EOS R6")
    assert t.keyword == "EOS R6"
    assert t.owner_id == 0
    assert t.price_min is None
    assert t.price_max is None
    assert t.exclude_words == []
    assert t.enabled is True
    assert t.id is None


def test_task_with_all_fields():
    t = Task(keyword="EOS R6", owner_id=5, price_min=8000, price_max=12000,
             exclude_words=["回收", "求购"], enabled=False, id=7)
    assert t.owner_id == 5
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
    assert m.owner_id == 0


from xianyu_monitor.models import Health


def test_health_defaults():
    h = Health()
    assert h.state == "ok"
    assert h.detail == ""


def test_health_states():
    assert Health(state="rate_limited").state == "rate_limited"
    assert Health(state="captcha", detail="need login").detail == "need login"
    assert Health(state="down").state == "down"


# ======================================================================
# NEW TESTS - User / MatchedEvent / Pydantic models
# ======================================================================

from xianyu_monitor.models import User, MatchedEvent


def test_user_defaults():
    u = User(username="alice")
    assert u.username == "alice"
    assert u.role == "user"
    assert u.id is None
    assert u.created_at == 0.0
    assert u.task_count is None


def test_user_with_all_fields():
    u = User(username="bob", role="admin", id=3, created_at=123.0, task_count=5)
    assert u.username == "bob"
    assert u.role == "admin"
    assert u.id == 3
    assert u.created_at == 123.0
    assert u.task_count == 5


def test_match_renamed_to_matchedevent():
    """Match should be an alias of MatchedEvent."""
    assert Match is MatchedEvent


def test_matchedevent_new_fields():
    ev = MatchedEvent(
        task_id=10,
        item_id="x1",
        title="T",
        price=100,
        url="u",
        owner_id=5,
        owner_username="alice",
        event_id=99,
        id=99,
    )
    assert ev.owner_id == 5
    assert ev.owner_username == "alice"
    assert ev.event_id == 99
    assert ev.id == 99


import pytest
from xianyu_monitor.models import TaskCreate, TaskUpdate, UserCreate, UserUpdate


# ---- TaskCreate / TaskUpdate ----

def test_task_create_owner_id_optional_defaults_none():
    tc = TaskCreate(keyword="K")
    assert tc.keyword == "K"
    assert tc.owner_id is None
    assert tc.enabled is True
    assert tc.exclude_words == []


def test_task_create_with_owner_id():
    tc = TaskCreate(keyword="K", owner_id=3)
    assert tc.keyword == "K"
    assert tc.owner_id == 3
    assert tc.enabled is True
    assert tc.exclude_words == []


def test_task_create_with_all_fields():
    tc = TaskCreate(
        keyword="K", owner_id=7,
        price_min=1, price_max=2,
        exclude_words=["a"], enabled=False,
    )
    assert tc.price_min == 1
    assert tc.price_max == 2
    assert tc.exclude_words == ["a"]
    assert tc.enabled is False


def test_task_update_optional_all_fields():
    tu = TaskUpdate()
    assert tu.keyword is None
    assert tu.owner_id is None
    assert tu.enabled is None


def test_task_update_with_fields():
    tu = TaskUpdate(keyword="K2", owner_id=9, enabled=True)
    assert tu.keyword == "K2"
    assert tu.owner_id == 9
    assert tu.enabled is True


# ---- UserCreate / UserUpdate validators ----

def test_usercreate_valid_role_admin():
    uc = UserCreate(username="a", role="admin")
    assert uc.role == "admin"


def test_usercreate_valid_role_user():
    uc = UserCreate(username="a", role="user")
    assert uc.role == "user"


def test_usercreate_default_role_user():
    uc = UserCreate(username="a")
    assert uc.role == "user"


def test_usercreate_invalid_role_raises():
    with pytest.raises(ValueError):
        UserCreate(username="a", role="superuser")


def test_usercreate_role_whitespace_and_case_normalized():
    uc = UserCreate(username="a", role="  ADMIN  ")
    assert uc.role == "admin"


def test_userupdate_valid_role_admin():
    uu = UserUpdate(role="admin")
    assert uu.role == "admin"


def test_userupdate_role_none_allowed():
    uu = UserUpdate(role=None)
    assert uu.role is None


def test_userupdate_invalid_role_raises():
    with pytest.raises(ValueError):
        UserUpdate(role="badrole")
