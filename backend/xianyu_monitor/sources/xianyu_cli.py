import json
import re
import subprocess

from xianyu_monitor.models import Health, Item


def _parse_price(raw) -> int:
    """闲鱼 price 可能是 '9500' / '9000元' / '面议' 等；取首个数字转 int 元，取不到返回 0。"""
    if raw is None:
        return 0
    m = re.search(r"\d+(?:\.\d+)?", str(raw))
    if not m:
        return 0
    return int(float(m.group(0)))


def _default_runner(args: list[str]) -> str:
    """默认子进程执行器：跑 xianyu CLI，返回 stdout；非零退出抛异常。"""
    proc = subprocess.run(args, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"xianyu-cli exited {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


class XianyuCliItemSource:
    """以子进程调用 xianyu-cli 的 ItemSource 实现。

    runner 可注入以便单测（默认走 subprocess，要求 `xianyu` 在 PATH）。
    """

    def __init__(self, runner=None, pages: int = 1, storage_state: str | None = None):
        self._runner = runner or _default_runner
        self._pages = pages
        self._storage_state = storage_state

    def _build_search_args(self, keyword: str, sort: str) -> list[str]:
        args = [
            "xianyu", "search", keyword,
            "--sort", "latest" if sort == "newest" else "default",
            "--format", "json",
            "--pages", str(self._pages),
            "--no-dedupe",
        ]
        if self._storage_state:
            args += ["--storage-state", self._storage_state]
        return args

    def search(self, keyword: str, *, sort: str = "newest") -> list[Item]:
        out = self._runner(self._build_search_args(keyword, sort))
        try:
            data = json.loads(out)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"xianyu-cli returned non-JSON: {e}") from e
        if not isinstance(data, list):
            return []
        items = []
        for row in data:
            item_id = str(row.get("item_id") or "")
            if not item_id:
                continue
            items.append(Item(
                id=item_id,
                title=str(row.get("title") or ""),
                price=_parse_price(row.get("price")),
                url=str(row.get("link") or ""),
                image=row.get("image_url"),
            ))
        return items

    def health_check(self) -> Health:
        try:
            out = self._runner(["xianyu", "status"])
        except Exception as e:
            return Health(state="down", detail=str(e))
        low = out.lower()
        if "not logged in" in low or "未登录" in out or "not logged" in low:
            return Health(state="captcha", detail="not logged in, run `xianyu login`")
        if "logged in" in low or "已登录" in out:
            return Health(state="ok")
        return Health(state="captcha", detail="login status unknown, run `xianyu login`")
