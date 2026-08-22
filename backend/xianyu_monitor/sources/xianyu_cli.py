import json
import os
import re
import shutil
import subprocess
import sys

from xianyu_monitor.models import Health, Item


def _parse_price(raw) -> int:
    """闲鱼 price 可能是 '9500' / '9000元' / '面议' 等；取首个数字转 int 元，取不到返回 0。"""
    if raw is None:
        return 0
    m = re.search(r"\d+(?:\.\d+)?", str(raw))
    if not m:
        return 0
    return int(float(m.group(0)))


def _find_xianyu_bin() -> str:
    """定位 xianyu 可执行文件。

    优先用 PATH（shutil.which）；找不到则从 sys.executable 同级 Scripts 目录
    找 xianyu.exe / xianyu（兼容 Windows 把 .exe 装在 Scripts 但 Scripts 不在
    PATH 的情况）。仍找不到则返回裸名 'xianyu'，由 subprocess 自然报错。
    """
    found = shutil.which("xianyu")
    if found:
        return found
    base = os.path.dirname(sys.executable)
    for name in ("xianyu.exe", "xianyu"):
        cand = os.path.join(base, "Scripts", name)
        if os.path.isfile(cand):
            return cand
    return "xianyu"


def _default_runner(args: list[str]) -> str:
    """默认子进程执行器：跑 xianyu CLI，返回 stdout；非零退出抛异常。

    args[0] 为裸名 'xianyu' 时，自动替换为 _find_xianyu_bin() 解析到的路径，
    以兼容 Python Scripts 目录不在 PATH 的环境。

    强制子进程用 UTF-8 输出（PYTHONIOENCODING=utf-8）并按 UTF-8 解码 stdout，
    避免 Windows 默认 GBK 编码下 xianyu-cli 的 print() 遇到 ¥ 等字符崩溃。
    """
    if args and args[0] == "xianyu":
        args = [_find_xianyu_bin()] + args[1:]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        args, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
        timeout=180, env=env,
    )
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
        # 新版 xianyu-cli 的 status 输出 JSON：
        #   {"logged_in": bool, "cookie_count": int, "goofish_cookie_count": int, ...}
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            # 老版本/异常输出回退到字符串匹配
            low = out.lower()
            if "not logged in" in low or "未登录" in out or "not logged" in low:
                return Health(state="captcha", detail="not logged in, run `xianyu login --qrcode`")
            if "logged in" in low or "已登录" in out:
                return Health(state="ok")
            return Health(state="captcha", detail=f"login status unknown: {out.strip()[:120]}")
        if not isinstance(data, dict):
            return Health(state="captcha", detail=f"unexpected status payload: {out.strip()[:120]}")
        logged_in = data.get("logged_in")
        if logged_in is True:
            return Health(state="ok")
        if logged_in is False:
            return Health(state="captcha", detail="not logged in, run `xianyu login --qrcode`")
        return Health(state="captcha", detail=f"login status unknown: {out.strip()[:120]}")
