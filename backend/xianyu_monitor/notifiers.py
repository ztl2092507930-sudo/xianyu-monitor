import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests

_log = logging.getLogger(__name__)

SERVERCHAN_ENDPOINT_TMPL = "https://sctapi.ftqq.com/{send_key}.send"


def _escape_title(raw: str, max_len: int = 32) -> str:
    """通知栏标题安全化：去控制字符 + HTML/form 特殊符 → 全角；截断到 max_len（服务端一般 32 字）。"""
    table = str.maketrans({
        "&": "＆", "<": "＜", ">": "＞", '"': "＂", "'": "＇",
        "|": "｜", "\\": "＼", "\n": " ", "\r": " ", "\t": " ",
    })
    cleaned = raw.translate(table).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1] + "…"
    return cleaned


def send_serverchan_sync(
    send_key: str,
    title: str,
    desp_md: str = "",
    *,
    timeout: float = 10.0,
    retries: int = 2,
) -> dict:
    """同步调用 Server酱 Turbo 推送（带重试）。返回服务端原始 JSON dict。

    失败（网络错误 / HTTP 非 2xx / 返回 code != 0）最终都会 raise RuntimeError。
    """
    if not send_key or not isinstance(send_key, str):
        raise ValueError("Server酱 send_key 不能为空")
    safe_title = _escape_title(title, max_len=32)
    url = SERVERCHAN_ENDPOINT_TMPL.format(send_key=send_key)
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = requests.post(
                url,
                data={"title": safe_title, "desp": desp_md or ""},
                timeout=timeout,
            )
            # Turbo 接口即便业务失败也一般返回 2xx，body JSON 含 code / message
            try:
                payload = resp.json()
            except ValueError as e:
                raise RuntimeError(
                    f"Server酱响应非 JSON: HTTP {resp.status_code} {resp.text[:200]}"
                ) from e
            if payload.get("code", 0) != 0:
                raise RuntimeError(
                    f"Server酱业务失败: code={payload.get('code')} "
                    f"msg={payload.get('message') or payload.get('msg')}"
                )
            return payload
        except Exception as e:  # noqa: BLE001 — 我们要统一最后报错
            last_err = e
            if attempt < retries:
                sleep_sec = 2 ** attempt  # 1s → 2s
                _log.warning(
                    "Server酱推送 attempt %s/%s 失败：%s；%ss 后重试",
                    attempt + 1, retries + 1, str(e)[:180], sleep_sec,
                )
                time.sleep(sleep_sec)
                continue
    raise RuntimeError(f"Server酱推送最终失败：{last_err}") from last_err


async def send_serverchan(*args, **kwargs) -> dict:
    """异步包装：把同步 requests 放线程池里跑，不阻塞事件循环。"""
    return await asyncio.to_thread(send_serverchan_sync, *args, **kwargs)


def md_url_change(new_url: str) -> tuple[str, str]:
    """外网地址变化时的推送模板 → (title, desp_md)。"""
    from urllib.parse import urlsplit
    hostname = urlsplit(new_url).hostname or new_url
    now_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    title = f"🌐 新外网地址 {hostname}"
    desp = (
        f"# 🌐 后台外网地址已更新\n\n"
        f"**点击下方直接打开管理台（已拼 /app 路径，登录即用）**：\n\n"
        f"👉 [打开闲鱼上新监控后台]({new_url}/app)\n\n"
        f"**完整 URL**：`{new_url}`\n\n"
        f"更新时间：{now_text}\n"
    )
    return title, desp


def md_test_push(cpolar_url: Optional[str]) -> tuple[str, str]:
    """测试推送模板 → (title, desp_md)。"""
    now_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    title = "🎉 推送通道测试成功！"
    if cpolar_url:
        desp = (
            f"**当前 cpolar 外网地址**：\n\n"
            f"👉 [直接打开后台]({cpolar_url}/app)\n\n"
            f"`{cpolar_url}`\n\n"
            f"时间：{now_text}\n"
        )
    else:
        desp = (
            f"当前尚未检测到 cpolar 公网地址（请确认 cpolar 已启动 + 映射了本地 8000 端口）。\n\n"
            f"时间：{now_text}\n"
        )
    return title, desp


@dataclass
class ServerChanNotifier:
    """小封装：存 settings_repo 引用，send 前动态取最新 send_key。

    这样前端改 SendKey 保存后立刻生效，不用重启后端。
    """

    get_send_key: Callable[[], Optional[str]]

    async def send(self, title: str, desp_md: str = "") -> dict:
        key = self.get_send_key()
        if not key:
            raise RuntimeError("尚未配置 Server酱 SendKey（先在前端「微信推送」卡片保存）")
        return await send_serverchan(key, title, desp_md)
