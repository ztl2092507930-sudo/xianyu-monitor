"""纯 HTTP 闲鱼搜索源：直接调 mtop 搜索接口，不走浏览器/Playwright。

2026-08-23 实测：xianyu-cli 的 Playwright 抓取被闲鱼风控（RGV587），
同一份登录态 cookie + 纯 Python requests 调 mtop API 可以正常返回搜索结果。

关键：
- 共用同一份登录态：~/.config/xianyu-cli/storage-state.json（xianyu-cli 登录好的 cookie）
- 不走 playwright，无浏览器指纹问题
- 签名：MD5(token + & + timestamp + & + APP_KEY + & + data_json_str)
  - token = cookie 中 _m_h5_tk 以 _ 为分隔的前半段
  - _m_h5_tk 不存在时，发一次无 sign 的 warmup GET，set-cookie 会下发
- 请求方式：POST application/x-www-form-urlencoded，form 里只有 data=xxx
- APP_KEY = 34839810（PC 搜索固定）
- API = mtop.taobao.idlemtopsearch.pc.search/1.0
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from xianyu_monitor.models import Health, Item

DEFAULT_STORAGE_STATE = Path.home() / ".config" / "xianyu-cli" / "storage-state.json"

SEARCH_API = "https://h5api.m.goofish.com/h5/mtop.taobao.idlemtopsearch.pc.search/1.0/"
APP_KEY = "34839810"
API_NAME = "mtop.taobao.idlemtopsearch.pc.search"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
RGV587_MARKER = "RGV587"


def load_cookie_dict(storage_state: str | None = None) -> dict[str, str]:
    """从 Playwright storage-state JSON 读 cookie 字典（与 xianyu-cli 共用登录态）。

    说明：Playwright/xianyu-cli 有时会把同名 cookie（比如跨域名同 name 或
    被刷新后重复写入 `_m_h5_tk`）留在 storage-state 里。如果直接灌入
    `requests.cookies.update()`，某些版本的 Requests/urllib3 会在 Cookies 类
    内部 merge 同名 entry 时抛出 "There are multiple cookies with name, ..."。

    这里按 (name, domain, path, partitionKey) 作为唯一键去重，同键保留
    「最后一条」（storage-state JSON 内顺序，一般就是最新写入的那条），
    再折成 {name: value} 字典给 `requests.Session().cookies.update()` 使用。
    """
    path = Path(storage_state) if storage_state else DEFAULT_STORAGE_STATE
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    deduped: dict[tuple, dict] = {}
    for c in data.get("cookies", []):
        if not c or c.get("name") is None:
            continue
        key = (
            str(c.get("name")),
            str(c.get("domain") or ""),
            str(c.get("path") or "/"),
            str(c.get("partitionKey") or ""),
        )
        deduped[key] = c
    return {
        c["name"]: c["value"] for c in deduped.values()
    }


def mtop_sign(token: str, t: str, app_key: str, data: str) -> str:
    """mtop H5 签名：md5(token & t & appKey & data)。"""
    return hashlib.md5(f"{token}&{t}&{app_key}&{data}".encode("utf-8")).hexdigest()


def _parse_price(raw) -> int:
    """闲鱼 price 是价格片段列表（[{text: ¥},{text: 9500}]），
    拼接后取首个数字转 int 元；含「万」按万元换算；取不到回退 clickParam.displayPrice。"""
    if isinstance(raw, list):
        text = "".join(
            str(part.get("text", ""))
            for part in raw
            if isinstance(part, dict)
        )
    else:
        text = str(raw or "")

    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return 0
    amount = float(m.group(0))
    if "万" in text:
        amount *= 10000
    return int(amount)


def _normalize_link(raw: str) -> str:
    """fleamarket://item?id=xxx → https://www.goofish.com/item?id=xxx"""
    if not raw:
        return ""
    if raw.startswith("fleamarket://"):
        return raw.replace("fleamarket://", "https://www.goofish.com/")
    if raw.startswith(("http://", "https://")):
        return raw
    # 兜底：从 targetUrl 的 query 提取 id
    m = re.search(r"[?&]id=(\d+)", raw)
    if m:
        return f"https://www.goofish.com/item?id={m.group(1)}"
    return raw


def _normalize_image(url) -> str | None:
    if not url:
        return None
    s = str(url)
    if s.startswith("//"):
        return f"https:{s}"
    if s.startswith(("http://", "https://")):
        return s
    return s


def _result_items(result_list: list, keyword: str) -> list[Item]:
    """把 mtop resultList 结构转成统一 Item。

    结构：resultList[i] = {
      'type': 'DX', 'data': {
        'item': { 'main': {
          'targetUrl': 'fleamarket://item?id=xxx&...',
          'exContent': {
            'itemId': '1047330506798',
            'title': '出个人自用苹果xsmax...',
            'picUrl': 'http://img.alicdn.com/...',
            'price': [ {text:'¥'}, {text:'795'}, ... ]
          },
          'clickParam': { 'args': {
            'item_id': '1047330506798',
            'displayPrice': 795,
          } }
        } }
      }
    }
    """
    items: list[Item] = []
    for row in result_list:
        if not isinstance(row, dict):
            continue
        item_wrap = row.get("data", {}).get("item")
        if not isinstance(item_wrap, dict):
            continue
        main = item_wrap.get("main", {})
        if not isinstance(main, dict):
            continue
        ex = main.get("exContent", {}) or {}
        args = (main.get("clickParam", {}) or {}).get("args", {}) or {}

        item_id = str(args.get("item_id") or ex.get("itemId") or "")
        if not item_id:
            continue

        price = _parse_price(ex.get("price"))
        if not price and args.get("displayPrice") is not None:
            try:
                price = int(float(str(args["displayPrice"])))
            except (TypeError, ValueError):
                price = 0

        image_url = ex.get("picUrl")
        if not image_url and args.get("picUrl") is not None:
            image_url = args.get("picUrl")

        # 解析上架时间（publishTime 毫秒时间戳）
        published_at = None
        pt = args.get("publishTime") or ex.get("publishTime")
        if pt:
            try:
                published_at = int(str(pt)) / 1000.0
            except (TypeError, ValueError):
                pass

        items.append(Item(
            id=item_id,
            title=str(ex.get("title") or args.get("title") or "未知标题"),
            price=price,
            url=_normalize_link(str(main.get("targetUrl") or "")),
            image=_normalize_image(image_url),
            published_at=published_at,
        ))
    return items


def _base_params(sign: str, t: str, data: str) -> dict:
    return {
        "jsv": "2.7.2",
        "appKey": APP_KEY,
        "t": t,
        "sign": sign,
        "v": "1.0",
        "type": "originaljson",
        "accountSite": "xianyu",
        "dataType": "json",
        "timeout": "20000",
        "api": API_NAME,
        "sessionOption": "AutoLoginOnly",
        "spm_cnt": "a21ybx.search.0.0",
        "spm_pre": "a21ybx.home.searchSuggest.1.4c053da64Wswaf",
    }


def _build_data(keyword: str, page: int, sort: str) -> dict:
    """构造 data 参数字典（与 goofish.com 搜索页 XHR 完全一致）。"""
    # sort=pubTime = 最新发布；'' = 综合
    if sort == "newest":
        sort_field = "pubTime"
        sort_value = ""
    else:
        sort_field = ""
        sort_value = ""
    return {
        "pageNumber": page,
        "keyword": keyword,
        "fromFilter": False,
        "rowsPerPage": 20,
        "sortValue": sort_value,
        "sortField": sort_field,
        "customDistance": "",
        "gps": "",
        "propValueStr": "",
        "customGps": "",
        "searchReqFromPage": "pcSearch",
        "extraFilterValue": "",
        "userPositionJson": "",
    }


class MtopHttpItemSource:
    """纯 HTTP 调闲鱼 mtop 搜索接口的 ItemSource。

    session 可注入以便单测；默认按需创建 requests.Session 并带上
    storage-state 里的 cookie。token（_m_h5_tk）首次使用时获取并缓存。
    """

    def __init__(
        self,
        storage_state: str | None = None,
        pages: int = 1,
        request_timeout: float = 30.0,
        page_spacing: float = 0.5,
        session=None,
    ):
        self._storage_state = storage_state
        self._pages = pages
        self._timeout = request_timeout
        self._page_spacing = page_spacing
        self._session = session
        self._token: str | None = None

    # ---------- 内部 ----------

    def reload_cookies(self) -> bool:
        """从磁盘重读 storage-state.json 并重灌 Session cookies。

        场景：浏览器侧完成滑块/风控验证后，新颁发的 x5sec 等凭证写在
        storage-state.json 里；内存 Session 是启动时的旧副本，需要在
        风控退避到期重试前重载，才能带上新凭证。返回是否成功加载。
        """
        try:
            cookies = load_cookie_dict(self._storage_state)
        except Exception:
            return False
        if not cookies:
            return False
        session = self._get_session()
        session.cookies.update(cookies)
        return True

    def _get_session(self):
        if self._session is None:
            import requests

            s = requests.Session()
            s.headers.update({
                "User-Agent": UA,
                "Referer": "https://www.goofish.com/",
                "Origin": "https://www.goofish.com",
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Content-Type": "application/x-www-form-urlencoded",
            })
            s.cookies.update(load_cookie_dict(self._storage_state))
            self._session = s
        return self._session

    def _ensure_token(self, session) -> str:
        """取 mtop 的 _m_h5_tk token；cookie 里没有就打一次无 sign 的 warmup GET，
        服务器会在响应 Set-Cookie 里下发（顺带可能触发风控/失败，无妨）。

        每次都从 session.cookies 读最新值——服务器会定期刷新 _m_h5_tk，
        缓存旧 token 签名会触发 FAIL_SYS_ILLEGAL_ACCESS::非法请求。

        注意：某些 Requests 版本在 Set-Cookie 重入时会往 jar 里写入同名 cookie
        （典型是 attempt 2 清旧 token 后 warmup 响应里再下发新的 _m_h5_tk），
        这会让 `session.cookies.get(name)` 抛 `CookieConflictError`。因此这里
        不直接用 `.get()`，而是遍历 jar，跳过过期的 entry，按「最后一条」取。
        """
        tk = self._safe_get_cookie(session, "_m_h5_tk")
        if not tk:
            # warmup 只带公共参数，不带 sign/token，会 FAIL_SYS_TOKEN_EMPTY 但 set-cookie 会下发 _m_h5_tk
            t = str(int(time.time() * 1000))
            dummy_data = json.dumps({"pageNumber": 1, "keyword": "", "fromFilter": False,
                                     "rowsPerPage": 20, "searchReqFromPage": "pcSearch"},
                                    ensure_ascii=False)
            try:
                session.get(
                    SEARCH_API,
                    params={
                        "jsv": "2.7.2",
                        "appKey": APP_KEY,
                        "v": "1.0",
                        "type": "originaljson",
                        "accountSite": "xianyu",
                        "dataType": "json",
                        "api": API_NAME,
                        "sessionOption": "AutoLoginOnly",
                        "spm_cnt": "a21ybx.search.0.0",
                        "t": t,
                    },
                    timeout=self._timeout,
                )
            except Exception:
                pass
            tk = self._safe_get_cookie(session, "_m_h5_tk")
        return tk.split("_")[0] if tk else ""

    @staticmethod
    def _safe_get_cookie(session, name: str) -> str:
        """从 RequestsCookieJar 里取指定 cookie 的值。

        当 jar 里存在同名 cookie（域名或 partition 不同 / 新旧并存）时，
        `RequestsCookieJar.get()` 会抛 `CookieConflictError`。这里自己遍历 jar，
        按 (未过期优先) → 「最后一条」的规则取值，避免冲突。
        """
        try:
            return session.cookies.get(name) or ""
        except Exception:
            pass
        now = time.time()
        latest_alive = None
        latest_any = None
        try:
            for m in session.cookies:
                if getattr(m, "name", None) != name:
                    continue
                exp = getattr(m, "expires", None)
                if isinstance(exp, (int, float)) and exp and exp < now:
                    latest_any = m
                    continue
                latest_alive = m
                latest_any = m
        except Exception:
            return ""
        chosen = latest_alive or latest_any
        return str(getattr(chosen, "value", "") or "") if chosen else ""

    @staticmethod
    def _safe_pop_cookie(session, name: str) -> None:
        """从 RequestsCookieJar 里彻底移除某 name 的所有 entry。

        `session.cookies.pop(name, None)` 在同名冲突时也会抛
        `CookieConflictError`，所以需要手工遍历 jar 的 _cookies 字典并删除。
        """
        try:
            # 直接调用 RequestsCookieJar.clear 最干净：按 name 清（domain/path 传 None 不清，所以不能传）
            # 所以退化为遍历 _cookies 容器（内部结构：{domain: {path: {name: Cookie}}}）
            jar = session.cookies
            # 兜底：尝试用标准 clear(name) 形式
            try:
                jar.clear(name)
            except (TypeError, Exception):
                pass
            # 如果还剩，做内部遍历
            try:
                store = getattr(jar, "_cookies", None)
                if store:
                    for domain in list(store.keys()):
                        paths = store.get(domain) or {}
                        for path in list(paths.keys()):
                            names = paths.get(path) or {}
                            if name in names:
                                del names[name]
            except Exception:
                pass
        except Exception:
            pass

    # ---------- ItemSource 接口 ----------

    def search(self, keyword: str, *, sort: str = "newest") -> list[Item]:
        session = self._get_session()
        items: list[Item] = []
        for page in range(1, self._pages + 1):
            data_dict = _build_data(keyword, page, sort)
            data_str = json.dumps(data_dict, separators=(",", ":"), ensure_ascii=False)
            payload: dict | None = None
            # 本页最多 3 次尝试：
            #   attempt 1: 按缓存 token 签名
            #   attempt 2: ILLEGAL_ACCESS 重读最新 token 再试；
            #             TOKEN_EXPIRED/EMPTY 先清空旧 token，再 warmup GET 取新 token 再试
            #   attempt 3: 兜底强制 warmup（attempt 2 的 ILLEGAL_ACCESS 后续仍失败时）
            for attempt in (1, 2, 3):
                if attempt >= 2:
                    # attempt 2 / 3 都走强制 warmup：清空 cookie 里的过期 token，
                    # 让 _ensure_token 做 GET warmup，服务端会在 Set-Cookie 响应里
                    # 下发新的 _m_h5_tk + _m_h5_tk_enc
                    self._safe_pop_cookie(session, "_m_h5_tk")
                    self._safe_pop_cookie(session, "_m_h5_tk_enc")
                token = self._ensure_token(session)
                t = str(int(time.time() * 1000))
                sign = mtop_sign(token, t, APP_KEY, data_str) if token else ""
                try:
                    resp = session.post(
                        SEARCH_API,
                        params=_base_params(sign, t, data_str),
                        data={"data": data_str},
                        timeout=self._timeout,
                    )
                    payload = resp.json()
                except Exception as e:
                    # 网络错误直接跳过当页，不抛
                    if page == 1:
                        raise RuntimeError(f"mtop search request failed: {e}") from e
                    payload = None
                    break
                ret = payload.get("ret") or []
                if any(RGV587_MARKER in str(x) for x in ret):
                    raise RuntimeError(_punish_message(payload))
                first_ret = str(ret[0]) if ret else ""
                # attempt 1 就返回 ILLEGAL_ACCESS / TOKEN_EXPIRED / TOKEN_EMPTY：
                # 下一轮会清空 + warmup 重试
                if attempt == 1 and (
                    "ILLEGAL_ACCESS" in first_ret
                    or "TOKEN_EXOIRED" in first_ret
                    or "TOKEN_EXPIRED" in first_ret
                    or "TOKEN_EMPTY" in first_ret
                ):
                    continue
                # attempt 2 仍然失败 -> 走 attempt 3（同样 warmup，但多给一次机会）
                if attempt == 2 and first_ret.startswith("FAIL_") \
                        and not first_ret.startswith("FAIL_SYS_TOKEN_EMPTY"):
                    continue
                break
            if payload is None:
                continue

            first_ret = str((payload.get("ret") or [""])[0])
            if first_ret.startswith("FAIL_") and not first_ret.startswith("FAIL_SYS_TOKEN_EMPTY"):
                raise RuntimeError(f"mtop search failed: {first_ret}")

            data = payload.get("data")
            if not isinstance(data, dict):
                continue
            result_list = data.get("resultList") or []
            if isinstance(result_list, list):
                items.extend(_result_items(result_list, keyword))

            if page < self._pages and self._page_spacing > 0:
                time.sleep(self._page_spacing)
        return items

    def health_check(self) -> Health:
        """登录态检查 + 快速搜索探测（1个关键词、1页，避免触发风控）。"""
        path = Path(self._storage_state) if self._storage_state else DEFAULT_STORAGE_STATE
        if not path.is_file():
            return Health(state="captcha", detail="no storage state, run `xianyu login --qrcode`")
        try:
            cookies = load_cookie_dict(self._storage_state)
        except Exception as e:
            return Health(state="down", detail=f"bad storage state: {e}")
        if not cookies:
            return Health(state="captcha", detail="storage state has no cookies, run `xianyu login --qrcode`")

        # 用一个轻量搜索关键词（"a" 1页）验证是否能拿结果。
        # catch 所有异常 -> 不是登录态而是 mtop 网络/RGV587 的问题。
        try:
            res = self.search("a", sort="default")
        except RuntimeError as e:
            msg = str(e)
            if RGV587_MARKER in msg:
                return Health(state="captcha", detail=msg[:200])
            if "xianyu-cli 闲鱼搜索接口要求登录校验" in msg or "登录校验" in msg:
                return Health(state="captcha", detail=msg[:200])
            return Health(state="down", detail=msg[:200])
        except Exception as e:
            return Health(state="down", detail=f"mtop search probe failed: {e}"[:200])

        return Health(state="ok")


def _punish_message(payload: dict) -> str:
    ret = payload.get("ret") or []
    msg = "; ".join(str(x) for x in ret) or "RGV587_ERROR::SM"
    data = payload.get("data") or {}
    url = ""
    if isinstance(data, dict):
        url = str(data.get("url") or data.get("h5url") or "")
    hint = (
        "闲鱼风控拦截(RGV587)。建议: 1)换闲鱼小号重新登录；"
        "2)冷却6-24小时；3)闲鱼App扫风控页二维码自助验证。"
    )
    if url:
        hint = f"{hint} 风控页: {url}"
    return f"{msg}。{hint}"
