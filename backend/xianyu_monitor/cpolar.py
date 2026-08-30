import asyncio
import glob as _glob
import logging
import os as _os
import re as _re
import shutil
import subprocess
from typing import Awaitable, Callable, Optional

import requests

_log = logging.getLogger(__name__)

# cpolar 本地管理 API 默认端口（cpolar 启动后本机自动监听）
DEFAULT_LOCAL_API_PORT = 9200
# 我们关心的本地后端端口（cpolar tunnel 映射到此端口）
TARGET_LOCAL_PORT = 8000
# cpolar 服务日志目录（Windows 默认路径；用户目录动态解析，不硬编码用户名）
_DEFAULT_LOG_DIRS = (
    _os.path.expandvars(r"%USERPROFILE%\.cpolar\logs"),
    r"C:\ProgramData\cpolar\logs",
    r"C:\Windows\System32\config\systemprofile\.cpolar\logs",
    r"C:\Windows\SysWOW64\config\systemprofile\.cpolar\logs",
)
_LOG_URL_RE = _re.compile(
    r'''"Url"\s*:\s*"(?P<url>https?://[^"]+)"'''
    r'''[^}]*?\s*"Protocol"\s*:\s*"(?P<proto>[^"]+)"'''
    r'''[^}]*?\s*"LocalAddr"\s*:\s*"(?P<local>[^"]*)"'''
)
_ESTABLISHED_RE = _re.compile(
    r"Tunnel established at (?P<url>https?://\S+?)(?:[\"'\s]|$)"
)


def _strip_delim_trailing(url: Optional[str]) -> Optional[str]:
    """移除 URL 末尾粘上来的分隔符（" ' } , ) 等）。"""
    if not isinstance(url, str) or not url:
        return url
    return url.rstrip("\"'};,) ")


def _parse_addr_port(addr: object) -> Optional[int]:
    """cpolar 的 config.addr 形如 "localhost:8000" / "http://localhost:8000" / "file://..." → 取端口号。"""
    if not isinstance(addr, str):
        return None
    hostport = addr
    if "://" in hostport:
        hostport = hostport.split("://", 1)[1]
    if "/" in hostport:
        hostport = hostport.split("/", 1)[0]
    if ":" not in hostport:
        return None
    port_s = hostport.rsplit(":", 1)[-1]
    try:
        return int(port_s)
    except (TypeError, ValueError):
        return None


def _pick_public_url(tunnels: list[dict]) -> Optional[str]:
    """从 tunnels[] 里挑映射到 TARGET_LOCAL_PORT(8000) 的那条；优先 https。"""
    if not tunnels:
        return None
    candidates: list[dict] = []
    for t in tunnels:
        if not isinstance(t, dict):
            continue
        cfg = t.get("config") or {}
        port = _parse_addr_port(cfg.get("addr"))
        proto = (t.get("proto") or "").lower()
        if port == TARGET_LOCAL_PORT:
            candidates.append(t)
    if not candidates:
        # 没命中 8000 → 退而求其次，拿 tunnels[0]（单条 tunnel 最常见）
        first = tunnels[0] if isinstance(tunnels[0], dict) else None
        if first and isinstance(first.get("public_url"), str):
            return first["public_url"].rstrip("/")
        return None
    # candidates 中优先 https
    for t in candidates:
        if (t.get("proto") or "").lower() == "https" and isinstance(t.get("public_url"), str):
            return t["public_url"].rstrip("/")
    # 否则取第一条 proto=http
    t = candidates[0]
    return t["public_url"].rstrip("/") if isinstance(t.get("public_url"), str) else None


def fetch_via_api(port: int = DEFAULT_LOCAL_API_PORT, timeout: float = 4.0) -> Optional[str]:
    """通过 cpolar 本地 REST API `GET /api/tunnels` 拿 URL。"""
    try:
        resp = requests.get(f"http://127.0.0.1:{port}/api/tunnels", timeout=timeout)
        if resp.status_code != 200:
            return None
        payload = resp.json()
    except Exception as e:  # noqa: BLE001
        _log.debug("cpolar local API 不可达 port=%s: %s", port, e)
        return None
    tunnels = payload.get("tunnels") if isinstance(payload, dict) else None
    if not isinstance(tunnels, list):
        return None
    return _pick_public_url(tunnels)


def fetch_via_cli(timeout: float = 8.0) -> Optional[str]:
    """兜底：`cpolar status --json` CLI。"""
    exe = shutil.which("cpolar")
    if not exe:
        return None
    try:
        r = subprocess.run(
            [exe, "status", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001
        _log.debug("cpolar status CLI 失败: %s", e)
        return None
    if r.returncode != 0:
        return None
    import json as _json
    try:
        payload = _json.loads(r.stdout)
    except (ValueError, TypeError):
        return None
    tunnels = payload.get("tunnels") if isinstance(payload, dict) else None
    if not isinstance(tunnels, list):
        return None
    return _pick_public_url(tunnels)


def fetch_via_logs(timeout: float = 2.0) -> Optional[str]:
    """兜底 2：读 cpolar 服务日志最后 200 行，找最新一条 NewTunnel/Tunnel established。

    国内付费版 cpolar（这台机器装的）启动的管理 API /api/tunnels 返回空 body，但服务日志里会写 URL。
    日志格式：cpolar_service.log.YYYYMMDD。
    """
    # 1) 找存在的日志目录
    dirs: list[str] = []
    for d in _DEFAULT_LOG_DIRS:
        try:
            import os
            if os.path.isdir(d):
                dirs.append(d)
        except Exception:
            pass
    # 环境变量覆盖（用于测试注入）
    import os as _os
    extra = _os.environ.get("CPOLAR_LOG_DIR")
    if extra:
        dirs.append(extra)
    if not dirs:
        return None
    # 2) 拿每个目录最新 2 个日志文件（按修改时间排序，取最后 3 个避免只滚到空文件）
    candidates: list[tuple[float, str]] = []
    for d in dirs:
        pattern = _os.path.join(d, "cpolar_service.log*")
        try:
            for p in _glob.glob(pattern):
                try:
                    candidates.append((_os.path.getmtime(p), p))
                except Exception:
                    pass
        except Exception:
            pass
    if not candidates:
        return None
    candidates.sort(reverse=True)
    newest_files = [p for _, p in candidates[:3]]

    # 3) 每个文件全量过一遍正则（找所有 URL）
    #    注意：隧道建立时间写在文件前面部分（凌晨 5 点），不能只读最后几百 KB。
    #    单文件一般 < 几十 MB，一次过几十 MB 文本是秒级；若超过 16 MB 则按块读取避免爆内存。
    MAX_IN_MEM_BYTES = 16 * 1024 * 1024
    CHUNK_BYTES = 4 * 1024 * 1024
    hits: list[tuple[float, int, str, str, str]] = []  # (mtime, approx_line_index, url, proto, local_addr)
    for fp in newest_files:
        try:
            mtime = _os.path.getmtime(fp)
        except Exception:
            mtime = 0.0
        try:
            fsize = _os.path.getsize(fp)
        except Exception:
            fsize = 0
        # 分块读，保留两行重叠（防止正则跨 chunk 截断 —— 不过我们的 regex 一行内所以不用 overlap 两行）
        buf = ""
        try:
            import io
            with io.open(fp, "r", encoding="utf-8", errors="replace") as f:
                while True:
                    data = f.read(CHUNK_BYTES)
                    if not data:
                        break
                    buf += data
                    # 处理完所有整行（末尾不完整的留在 buf 下次拼接）
                    if "\n" in buf:
                        cut = buf.rfind("\n")
                        chunk = buf[:cut]
                        buf = buf[cut + 1:]
                    else:
                        chunk = ""
                    # 扫描 chunk
                    for m in _LOG_URL_RE.finditer(chunk):
                        try:
                            url = m.group("url")
                        except (IndexError, Exception):
                            url = m.group(1) if m.groups() else None
                            if not url:
                                continue
                        try:
                            proto = (m.group("proto") or "").lower()
                        except (IndexError, Exception):
                            proto = ""
                        try:
                            local = m.group("local") or ""
                        except (IndexError, Exception):
                            local = ""
                        approx = m.start()
                        hits.append((mtime, approx, url, proto, local))
                    for m3 in _ESTABLISHED_RE.finditer(chunk):
                        u = m3.group("url")
                        pt = "https" if u.startswith("https://") else "http"
                        hits.append((mtime, m3.start(), u, pt, ""))
            # 处理 buf 残留（最后不完整那一段也扫，避免末尾没换行的命中漏掉）
            if buf:
                for m in _LOG_URL_RE.finditer(buf):
                    try:
                        u = m.group("url")
                    except (IndexError, Exception):
                        u = m.group(1) if m.groups() else None
                        if not u:
                            continue
                    try:
                        pt = (m.group("proto") or "").lower()
                    except (IndexError, Exception):
                        pt = ""
                    try:
                        lc = m.group("local") or ""
                    except (IndexError, Exception):
                        lc = ""
                    hits.append((mtime, fsize + m.start(), u, pt, lc))
                for m3 in _ESTABLISHED_RE.finditer(buf):
                    u = m3.group("url")
                    pt = "https" if u.startswith("https://") else "http"
                    hits.append((mtime, fsize + m3.start(), u, pt, ""))
        except Exception as e:  # noqa: BLE001
            _log.debug("读 cpolar 日志 %s 失败: %s", fp, e)
            continue
    if not hits:
        return None
    # 4) 优先级：映射 8000 端口 > https；同等级按 mtime desc 最新（即最新建立的那条）
    #    （同一 tunnel 在重连时会在更晚的 mtime 写一次同样 URL/或新 URL，靠 files mtime + 近似 offset desc 最新优先即可）
    def _score(hit):
        _, _, url, proto, local = hit
        port = _parse_addr_port(local) if local else None
        port_match = 100 if port == TARGET_LOCAL_PORT else (10 if port is None else 0)
        proto_score = {"https": 10, "http": 5}.get(proto or "", 0)
        return port_match + proto_score
    hits_sorted = sorted(hits, key=lambda h: (_score(h), h[0], h[1]), reverse=True)
    best = hits_sorted[0]
    best_url = _strip_delim_trailing(best[2])
    # 去末尾字符后再 rstrip("/")，保证 URL 干净
    if best_url:
        best_url = best_url.rstrip("/")
    return best_url or None


def get_current_public_url() -> Optional[str]:
    """入口：本地 API → CLI 兜底 → 服务日志兜底（国内 cpolar 管理 API 常返回空 body）。"""
    url = fetch_via_api()
    if url:
        return _strip_delim_trailing(url).rstrip("/") if url else url
    url = fetch_via_cli()
    if url:
        return _strip_delim_trailing(url).rstrip("/") if url else url
    return fetch_via_logs()


# ── 后台监控 task ─────────────────────────────────────────────────────────────


class CpolarMonitor:
    """轮询 cpolar 当前公网 URL，变化时触发异步回调。"""

    def __init__(
        self,
        get_last_url: Callable[[], Optional[str]],
        set_last_url: Callable[[str], None],
        get_last_push_at: Callable[[], Optional[float]],
        set_last_push_at: Callable[[float], None],
        on_change: Callable[[str, str], Awaitable[None]],  # (old_url, new_url) -> None
        *,
        interval_sec: int = 60,
        min_push_gap_sec: int = 30,
    ) -> None:
        self._get_last_url = get_last_url
        self._set_last_url = set_last_url
        self._get_last_push_at = get_last_push_at
        self._set_last_push_at = set_last_push_at
        self._on_change = on_change
        self._interval = int(interval_sec)
        self._min_gap = int(min_push_gap_sec)
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_once(self, *, force_push: bool = False) -> dict:
        """单次检测。返回 {'prev_url', 'new_url', 'pushed', 'error'}。

        - URL 没变且 force_push=False → pushed=False 直接返回
        - URL 变了 或 force_push=True → 且 节流窗口允许 → await on_change 并记 last_push_at
        - 节流窗口内（最近 N 秒推过）+ force_push=True → 仍然允许（因为是用户手动点的立即推送）
        """
        import time as _time
        prev_url = self._get_last_url()
        try:
            new_url = await asyncio.to_thread(get_current_public_url)
        except Exception as e:  # noqa: BLE001
            _log.warning("cpolar 检测异常: %s", e)
            return {"prev_url": prev_url, "new_url": None,
                    "pushed": False, "error": f"检测失败: {e}"}
        changed = (prev_url != new_url and new_url is not None)
        should_push = False
        error: Optional[str] = None
        pushed = False
        if changed:
            should_push = True
        elif force_push and new_url:
            should_push = True
        if should_push:
            last_at = self._get_last_push_at() or 0.0
            now = _time.time()
            if not force_push and (now - last_at) < self._min_gap:
                # 非强制推送且节流窗口内，先不推（等下一轮循环），但记录最新 URL 避免以后每次都触发 changed 分支
                should_push = False
            if should_push:
                try:
                    old = prev_url or ""
                    # 真变化时传 (old, new)；force_push 且没变时，为了模板渲染一致也传 (new, new)，调用方按内容渲染即可
                    await self._on_change(old, new_url)
                    pushed = True
                    self._set_last_push_at(now)
                except Exception as e:  # noqa: BLE001
                    _log.error("cpolar URL 变化推送失败: %s", e)
                    error = f"推送失败: {e}"
        # 始终把最新 URL 落库（即使没推或推送失败——下次有变化还能对比）
        if new_url is not None:
            try:
                self._set_last_url(new_url)
            except Exception as e:  # noqa: BLE001
                _log.warning("保存 cpolar last_url 失败: %s", e)
                if not error:
                    error = f"保存 last_url 失败: {e}"
        return {"prev_url": prev_url, "new_url": new_url,
                "pushed": pushed, "error": error}

    async def run_forever(self) -> None:
        """启动时立即跑一次，然后每 interval_sec 跑一次，直到 stop() 调用或 app shutdown。"""
        # 第一轮 immediately
        await self.run_once()
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                pass
            if self._stop.is_set():
                break
            try:
                await self.run_once()
            except Exception as e:  # noqa: BLE001
                _log.exception("cpolar monitor tick 异常: %s", e)
