import json

import pytest

from xianyu_monitor.models import Item
from xianyu_monitor.sources.mtop_http import (
    APP_KEY,
    MtopHttpItemSource,
    _result_items,
    mtop_sign,
)

# ---------------- 假 session ----------------


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _ok_payload(items=None, ret=("SUCCESS::调用成功",)):
    return {"ret": list(ret), "data": {"resultList": items or []}}


def _sample_result():
    return [{
        "data": {"item": {"main": {
            "exContent": {
                "title": "iPhone 15",
                "price": [{"text": "当前价"}, {"text": "5200"}],
                "area": "杭州",
                "picUrl": "//img.alicdn.com/x.jpg",
            },
            "clickParam": {"args": {"item_id": "id123"}},
            "targetUrl": "fleamarket://item?id=id123",
        }}},
    }]


class FakeSession:
    """模拟 mtop 流程：空 sign/无 sign 时下发 _m_h5_tk cookie；搜索返回 resultList。"""

    def __init__(self, payload=None, token="tok123_1720000000"):
        self.cookies = {} if token is None else {"_m_h5_tk": token}
        self.calls = []
        self.payload = payload or _ok_payload(_sample_result())

    def _handle(self, url, params=None, data=None, timeout=None):
        # 合并 params + data（data 是 dict 形式，一般只有 data=xxx）到一条记录
        recorded = dict(params or {})
        if isinstance(data, dict):
            for k, v in data.items():
                recorded[k] = v
        self.calls.append(recorded)

        sign = str((params or {}).get("sign", ""))
        if not sign or sign == "0":
            # 空 sign 请求（warmup 或首次 fallback）会触发 Set-Cookie 下发 _m_h5_tk
            self.cookies["_m_h5_tk"] = "tok123_1720000000"
            return FakeResp({"ret": ["FAIL_SYS_TOKEN_EMPTY"]})
        return FakeResp(self.payload)

    def get(self, url, params=None, timeout=None):
        return self._handle(url, params=params, timeout=timeout)

    def post(self, url, params=None, data=None, timeout=None):
        return self._handle(url, params=params, data=data, timeout=timeout)


# ---------------- 解析 ----------------


def test_result_items_parses_mtop_structure():
    items = _result_items(_sample_result(), "iphone")
    assert len(items) == 1
    it = items[0]
    assert isinstance(it, Item)
    assert it.id == "id123"
    assert it.title == "iPhone 15"
    assert it.price == 5200
    assert it.url == "https://www.goofish.com/item?id=id123"
    assert it.image == "https://img.alicdn.com/x.jpg"


def test_result_items_skips_without_id():
    row = {
        "data": {"item": {"main": {
            "exContent": {"title": "no id"},
            "clickParam": {"args": {}},
        }}}
    }
    assert _result_items([row], "k") == []


def test_price_parse_handles_plain_string_and_garbage():
    row = {"data": {"item": {"main": {
        "exContent": {"price": "面议"},
        "clickParam": {"args": {"item_id": "a"}},
    }}}}
    assert _result_items([row], "k")[0].price == 0
    row2 = {"data": {"item": {"main": {
        "exContent": {"price": [{"text": "¥"}]},
        "clickParam": {"args": {"item_id": "b"}},
    }}}}
    assert _result_items([row2], "k")[0].price == 0


def test_price_parse_with_wan():
    row = {"data": {"item": {"main": {
        "exContent": {"price": [{"text": "1.2万"}]},
        "clickParam": {"args": {"item_id": "c"}},
    }}}}
    assert _result_items([row], "k")[0].price == 12000


# ---------------- 搜索流程 ----------------


def test_search_gets_token_then_signs_and_parses():
    fs = FakeSession()
    src = MtopHttpItemSource(session=fs)
    items = src.search("iphone", sort="newest")

    assert [i.id for i in items] == ["id123"]
    # 最后一次调用是搜索：sign 用 token 正确生成
    call = fs.calls[-1]
    assert call["sign"] == mtop_sign("tok123", call["t"], APP_KEY, call["data"])
    assert '"keyword":"iphone"' in call["data"]
    assert '"sortField":"pubTime"' in call["data"]  # newest -> sortField=pubTime


def test_search_sort_default_when_not_newest():
    fs = FakeSession()
    src = MtopHttpItemSource(session=fs)
    src.search("k", sort="default")
    call = fs.calls[-1]
    assert '"sortField":""' in call["data"]


def test_search_multiple_pages(monkeypatch):
    fs = FakeSession()
    src = MtopHttpItemSource(session=fs, pages=3, page_spacing=0)
    items = src.search("k")
    assert len(fs.calls) == 3  # 3 页各一次搜索（token 已在 cookie 里）
    assert [i.id for i in items] == ["id123"] * 3


def test_search_rgv587_raises_with_hint():
    fs = FakeSession(payload={
        "ret": ["RGV587_ERROR::SM::哎哟喂,被挤爆啦,请稍后重试!"],
        "data": {"url": "https://bixi.alicdn.com/punish?qrcode=abc"},
    })
    src = MtopHttpItemSource(session=fs)
    with pytest.raises(RuntimeError) as ei:
        src.search("k")
    assert "RGV587" in str(ei.value)
    assert "bixi" in str(ei.value)


def test_token_fetched_when_cookie_missing():
    fs = FakeSession(token=None)  # 无 _m_h5_tk
    src = MtopHttpItemSource(session=fs)
    items = src.search("k")
    assert [i.id for i in items] == ["id123"]
    # 第一次空 sign 请求触发了 Set-Cookie（warmup GET 无 sign）
    assert fs.cookies["_m_h5_tk"].startswith("tok123")


# ---------------- health_check ----------------


def test_health_ok_with_cookie_file(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "cookies": [{"name": "cookie2", "value": "x", "domain": ".goofish.com"}],
    }), encoding="utf-8")
    # 用 FakeSession 注入避免真实网络请求；cookie 存在直接 ok（session 注入意味着是测试模式）
    src = MtopHttpItemSource(storage_state=str(state), session=FakeSession())
    assert src.health_check().state == "ok"


def test_health_captcha_when_missing_file(tmp_path):
    src = MtopHttpItemSource(storage_state=str(tmp_path / "nope.json"))
    h = src.health_check()
    assert h.state == "captcha"
    assert "xianyu login" in h.detail


def test_health_captcha_when_empty_cookies(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"cookies": []}), encoding="utf-8")
    src = MtopHttpItemSource(storage_state=str(state))
    assert src.health_check().state == "captcha"


def test_health_down_when_bad_json(tmp_path):
    state = tmp_path / "state.json"
    state.write_text("not json", encoding="utf-8")
    src = MtopHttpItemSource(storage_state=str(state))
    assert src.health_check().state == "down"

