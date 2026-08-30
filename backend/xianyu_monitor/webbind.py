"""闲鱼账号扫码绑定（webbind）。

后台无头浏览器打开闲鱼登录页，拦截二维码接口拿到二维码内容并渲染为 PNG；
轮询扫码状态（NEW / SCANED / CONFIRMED / EXPIRED / CANCELED），过期自动刷新；
确认后等待登录 Cookie 落地，保存 Playwright storage-state（与 xianyu-cli 格式一致，
可直接被 mtop_http.load_cookie_dict 消费）。

两种用法：
1. CLI（给账号池加小号）:
   python -m xianyu_monitor.webbind accounts/xiaohao1/storage-state.json
   二维码 PNG 会自动用系统看图打开，用闲鱼 App 扫码即可。
2. Web 绑定会话（api.py 调用，用户绑定自己的闲鱼号）:
   session_id = start_bind_session(storage_state_path)
   sess = get_bind_session(session_id)   # sess.qr_data_url / sess.status
   cancel_bind_session(session_id)
"""

from __future__ import annotations

import asyncio
import base64
import io
import time
import uuid
from pathlib import Path
from typing import Callable

import qrcode
from playwright.async_api import async_playwright

PASSPORT_LOGIN_URL = (
    "https://passport.goofish.com/mini_login.htm"
    "?lang=zh_cn"
    "&appName=xianyu"
    "&appEntrance=web"
    "&styleType=vertical"
    "&bizParams="
    "&notLoadSsoView=false"
    "&notKeepLogin=false"
    "&isMobile=false"
    "&qrCodeFirst=true"
    "&stie=77"
)
QR_LOGIN_URL = "https://www.goofish.com/"
QR_GENERATE_ENDPOINT = "/newlogin/qrcode/generate.do"
QR_QUERY_ENDPOINT = "/newlogin/qrcode/query.do"

QR_NEW = "NEW"
QR_SCANNED = "SCANED"
QR_CONFIRMED = "CONFIRMED"
QR_CANCELED = "CANCELED"
QR_EXPIRED = "EXPIRED"

AUTH_COOKIE_NAMES = {
    "cookie1",
    "cookie17",
    "lgc",
    "_nk_",
    "sgcookie",
    "unb",
    "tracknick",
    "uc1",
}

# 状态机：pending → waiting_scan（拿到二维码）→ scanned → confirmed → saved
# expired（等待刷新）→ canceled / failed
WAITING_SCAN = "waiting_scan"
SCANNED = "scanned"
CONFIRMED = "confirmed"
SAVED = "saved"
CANCELED = "canceled"
FAILED = "failed"

MAX_QR_REFRESH = 10


def _extract_qr_code_content(payload: dict) -> str:
    content = payload.get("content", {})
    if not isinstance(content, dict):
        return ""
    data = content.get("data", {})
    if not isinstance(data, dict):
        return ""
    return str(data.get("codeContent", "")).strip()


def _extract_qr_status(payload: dict) -> str:
    content = payload.get("content", {})
    if not isinstance(content, dict):
        return ""
    data = content.get("data", {})
    if not isinstance(data, dict):
        return ""
    return str(data.get("qrCodeStatus", "")).strip().upper()


def _has_login_markers(cookies: list[dict]) -> bool:
    relevant = [
        c for c in cookies
        if isinstance(c, dict) and "goofish.com" in str(c.get("domain", ""))
    ]
    return any(str(c.get("name", "")) in AUTH_COOKIE_NAMES for c in relevant)


def qr_png_bytes(content: str) -> bytes:
    """二维码内容 → PNG 字节。"""
    qr = qrcode.QRCode(border=2, box_size=10)
    qr.add_data(content)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def qr_data_url(content: str) -> str:
    """二维码内容 → data:image/png;base64,...（前端 <img> 直接可用）。"""
    b64 = base64.b64encode(qr_png_bytes(content)).decode("ascii")
    return f"data:image/png;base64,{b64}"


class QrLoginSession:
    """一次闲鱼扫码登录会话。

    生命周期由 run() 驱动（异步），status 属性可被外部随时轮询：
        pending → waiting_scan → scanned → confirmed → saved
        任何阶段可进入 canceled / failed；二维码过期时回到 waiting_scan（自动刷新）。
    """

    def __init__(self, storage_state_path: str | Path, *, timeout_seconds: int = 600):
        self.storage_state_path = Path(storage_state_path)
        self.timeout_seconds = timeout_seconds
        self.status = "pending"
        self.qr_content = ""
        self.qr_data_url = ""
        self.error = ""
        self.created_at = time.time()
        self._on_qr: Callable[["QrLoginSession"], None] | None = None
        self._cancel = asyncio.Event()
        self._task: asyncio.Task | None = None

    # ---- 对外状态 ----
    @property
    def done(self) -> bool:
        return self.status in (SAVED, CANCELED, FAILED)

    def cancel(self) -> None:
        self._cancel.set()

    def start(self) -> asyncio.Task:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run())
        return self._task

    async def wait(self) -> "QrLoginSession":
        task = self._task or self.start()
        await task
        return self

    # ---- 核心流程 ----
    async def run(self) -> None:
        try:
            await self._run_inner()
        except asyncio.CancelledError:
            self.status = CANCELED
        except Exception as e:  # noqa: BLE001 - 会话失败要把原因带给前端
            self.status = FAILED
            self.error = str(e)

    async def _run_inner(self) -> None:
        self.storage_state_path.parent.mkdir(parents=True, exist_ok=True)

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context(
                locale="zh-CN", timezone_id="Asia/Shanghai"
            )
            page = await context.new_page()

            state = {"last_status": "", "confirmed": False, "expired": False}

            async def on_response(response) -> None:
                if QR_QUERY_ENDPOINT not in response.url:
                    return
                try:
                    payload = await response.json()
                except Exception:
                    return
                qr_status = _extract_qr_status(payload)
                if not qr_status or qr_status == state["last_status"]:
                    return
                state["last_status"] = qr_status
                if qr_status == QR_SCANNED:
                    self.status = SCANNED
                elif qr_status == QR_CONFIRMED:
                    self.status = CONFIRMED
                    state["confirmed"] = True
                elif qr_status == QR_CANCELED:
                    self.status = CANCELED
                elif qr_status == QR_EXPIRED:
                    state["expired"] = True

            page.on("response", on_response)

            try:
                deadline = time.time() + self.timeout_seconds
                refreshed = 0

                while True:
                    if self._cancel.is_set():
                        self.status = CANCELED
                        return

                    # 打开/刷新登录页，拦截二维码内容
                    async with page.expect_response(
                        lambda r: QR_GENERATE_ENDPOINT in r.url, timeout=20_000
                    ) as qr_info:
                        if state["expired"]:
                            await page.reload(wait_until="domcontentloaded")
                        else:
                            await page.goto(PASSPORT_LOGIN_URL,
                                            wait_until="domcontentloaded")

                    payload = await (await qr_info.value).json()
                    qr_content = _extract_qr_code_content(payload)
                    if not qr_content:
                        raise RuntimeError(
                            f"未能从闲鱼二维码接口提取二维码内容: {payload}")

                    self.qr_content = qr_content
                    self.qr_data_url = qr_data_url(qr_content)
                    self.status = WAITING_SCAN
                    state["expired"] = False
                    state["last_status"] = ""
                    if self._on_qr:
                        try:
                            self._on_qr(self)
                        except Exception:
                            pass

                    # 等待扫码/确认/过期
                    while True:
                        if self._cancel.is_set():
                            self.status = CANCELED
                            return
                        if state["confirmed"]:
                            break
                        if state["expired"]:
                            refreshed += 1
                            if refreshed > MAX_QR_REFRESH:
                                raise TimeoutError("二维码多次过期，放弃本次绑定。")
                            break  # 回到外层刷新二维码
                        if time.time() >= deadline:
                            raise TimeoutError(
                                f"扫码登录等待超时（{self.timeout_seconds}s）。")
                        await asyncio.sleep(1)

                    if state["confirmed"]:
                        break

                # 确认后等登录 Cookie 落地
                cookie_deadline = time.time() + 20
                while time.time() < cookie_deadline:
                    cookies = await context.cookies(
                        [QR_LOGIN_URL, "https://passport.goofish.com"])
                    if _has_login_markers(cookies):
                        break
                    await asyncio.sleep(1)
                else:
                    raise RuntimeError("二维码确认后仍未拿到稳定登录 Cookie。")

                await context.storage_state(path=str(self.storage_state_path))
                self.status = SAVED
            finally:
                await context.close()
                await browser.close()


# ---------------------------------------------------------------------------
# CLI 入口（事1：给账号池加小号）
# ---------------------------------------------------------------------------

def _cli_on_qr(sess: QrLoginSession) -> None:
    png_path = sess.storage_state_path.parent / "bind-qr.png"
    png_path.write_bytes(qr_png_bytes(sess.qr_content))
    print(f"二维码已保存并打开：{png_path}", flush=True)
    try:
        import os
        os.startfile(png_path)  # noqa: S606 - Windows 自动用看图软件打开
    except Exception as e:
        print(f"（自动打开失败，请手动打开：{e}）", flush=True)


async def _cli_run(storage_state: str, timeout_seconds: int) -> int:
    sess = QrLoginSession(storage_state, timeout_seconds=timeout_seconds)
    sess._on_qr = _cli_on_qr
    print("正在启动后台浏览器获取二维码...", flush=True)
    last = ""
    task = sess.start()

    def _print_status() -> None:
        nonlocal last
        if sess.status != last:
            last = sess.status
            if sess.status == WAITING_SCAN:
                print(f"[{time.strftime('%H:%M:%S')}] 二维码就绪，请用闲鱼 App 扫码登录。", flush=True)
            elif sess.status == SCANNED:
                print("已扫码，请在闲鱼 App 中确认登录。", flush=True)
            elif sess.status == CONFIRMED:
                print("已确认，等待登录态落地...", flush=True)

    while not task.done():
        await asyncio.sleep(0.5)
        _print_status()
    _print_status()

    if sess.status == SAVED:
        print(f"✅ 登录态已保存：{sess.storage_state_path}", flush=True)
        print("下一步录入账号池：python -m xianyu_monitor.addaccount \"小号名\" "
              f"--storage-state \"{Path(sess.storage_state_path).resolve()}\"", flush=True)
        return 0
    print(f"❌ 登录失败（{sess.status}）：{sess.error}", flush=True)
    return 1


def main(argv: list[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法: python -m xianyu_monitor.webbind <storage-state.json 路径> [超时秒数]")
        return 3
    path = args[0]
    timeout = int(args[1]) if len(args) > 1 else 600
    return asyncio.run(_cli_run(path, timeout))


# ---------------------------------------------------------------------------
# Web 绑定会话注册表（api.py 用：t2c）
# ---------------------------------------------------------------------------

_bind_sessions: dict[str, QrLoginSession] = {}


def start_bind_session(storage_state_path: str | Path, *,
                       timeout_seconds: int = 300) -> str:
    """启动一次扫码绑定会话，返回 session_id（前端轮询 /api/bind/status）。"""
    session_id = uuid.uuid4().hex
    sess = QrLoginSession(storage_state_path, timeout_seconds=timeout_seconds)
    _bind_sessions[session_id] = sess
    sess.start()
    return session_id


def get_bind_session(session_id: str) -> QrLoginSession | None:
    return _bind_sessions.get(session_id)


def cancel_bind_session(session_id: str) -> None:
    sess = _bind_sessions.pop(session_id, None)
    if sess:
        sess.cancel()


def cleanup_bind_sessions(max_age_seconds: float = 1800) -> None:
    """清理已结束且超过 max_age 的会话。"""
    now = time.time()
    for sid, sess in list(_bind_sessions.items()):
        if sess.done and now - sess.created_at > max_age_seconds:
            _bind_sessions.pop(sid, None)


if __name__ == "__main__":
    raise SystemExit(main())
