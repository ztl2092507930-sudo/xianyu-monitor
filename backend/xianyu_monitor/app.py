"""组合根：装配所有模块，提供 build_app() 与生产启动入口。

默认 source 是 MtopHttpItemSource（纯 HTTP 调 mtop 搜索接口，无 Playwright
浏览器指纹问题，共用 xianyu-cli 的登录态 cookie）。测试或安全模式可注入 FakeItemSource。

数据源切换：环境变量 XIANYU_MONITOR_SOURCE
  - mtop-http     （默认，推荐）: 纯 HTTP 调 mtop.taobao.idlemtopsearch.pc.search
  - xianyu-cli              : 子进程调 Playwright 抓 goofish.com（不推荐，RGV587 风控
    封禁严重，仅保留做对比/回退）
"""

import os

from xianyu_monitor.api import create_app
from xianyu_monitor.config import Settings
from xianyu_monitor.push import PushHub
from xianyu_monitor.scanner import Scanner
from xianyu_monitor.sources.xianyu_cli import XianyuCliItemSource
from xianyu_monitor.store import (
    Account, AccountsRepo, get_connection, TaskRepo, SeenRepo,
    MatchRepo, HealthRepo, UsersRepo, SessionsRepo,
)

SOURCE_NAME = "default"


def build_default_source():
    """按 XIANYU_MONITOR_SOURCE 环境变量选择真实闲鱼数据源（单账号默认源）。"""
    name = os.environ.get("XIANYU_MONITOR_SOURCE", "mtop-http").strip().lower()
    if name == "mtop-http":
        from xianyu_monitor.sources.mtop_http import MtopHttpItemSource
        return MtopHttpItemSource()
    if name == "xianyu-cli":
        return XianyuCliItemSource()
    raise ValueError(f"unknown XIANYU_MONITOR_SOURCE: {name!r} (use mtop-http or xianyu-cli)")


def _build_source_for_account(acc: Account):
    """为 Account 构建对应 ItemSource 实例（按 source_type 分发）。"""
    t = (acc.source_type or "mtop-http").strip().lower()
    if t == "mtop-http":
        from xianyu_monitor.sources.mtop_http import MtopHttpItemSource
        return MtopHttpItemSource(storage_state=acc.storage_state)
    if t == "xianyu-cli":
        # XianyuCliItemSource 本身不接受 cookie 路径（它直接调 xianyu cli），
        # 多账号情况下不推荐这个类型，保留作为兜底
        return XianyuCliItemSource()
    raise ValueError(f"unknown account source_type: {t!r} for account {acc.name!r}")


def _load_account_sources(accounts_repo: AccountsRepo) -> list[tuple[str, object]]:
    """从 accounts 表加载启用的账号并返回 [(name, source), ...]；空表返回 []。"""
    result: list[tuple[str, object]] = []
    for acc in accounts_repo.list(only_enabled=True):
        try:
            src = _build_source_for_account(acc)
            result.append((acc.name, src))
        except Exception as e:
            # 某个账号配置坏了（storage_state 路径不存在 / 读失败），跳过不影响其他账号
            print(f"[account-pool] 跳过账号 {acc.name!r}: {e}")
    return result


def build_app(settings: Settings | None = None, source=None):
    """装配所有模块并返回 (app, push_hub, scanner)。

    账号加载优先级：
    1) 调用方注入单个 source → 用它（兼容单账号旧接口）
    2) accounts 表有启用记录 → 按记录构造多账号池轮询
    3) 都没有 → build_default_source()（读 ~/.config/xianyu-cli 的默认登录态）
    """
    settings = settings or Settings()
    conn = get_connection(settings.db_path)
    task_repo = TaskRepo(conn)
    seen_repo = SeenRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    users_repo = UsersRepo(conn)
    sessions_repo = SessionsRepo(conn)
    accounts_repo = AccountsRepo(conn)
    hub = PushHub(match_repo=match_repo)

    scanner_kwargs = {
        "task_repo": task_repo,
        "seen_repo": seen_repo,
        "match_repo": match_repo,
        "settings": settings,
        "on_match": hub.broadcast,
        "health_repo": health_repo,
        "on_health": lambda h: None,
        "source_name": SOURCE_NAME,
        "on_scan": hub.broadcast_scan,
        "users_repo": users_repo,  # 用户自有号路由 + 扫描档位
    }
    if source is not None:
        # 调用方显式注入：单账号兼容模式
        scanner = Scanner(source=source, **scanner_kwargs)
    else:
        sources = _load_account_sources(accounts_repo)
        if sources:
            scanner = Scanner(sources=sources, **scanner_kwargs)
            print(f"[account-pool] 已加载 {len(sources)} 个账号: {[n for n,_ in sources]}")
        else:
            # 账号池为空：回退到默认单账号（保持老用户零配置可用）
            scanner = Scanner(source=build_default_source(), **scanner_kwargs)
    app = create_app(
        task_repo=task_repo,
        match_repo=match_repo,
        health_repo=health_repo,
        push_hub=hub,
        users_repo=users_repo,
        sessions_repo=sessions_repo,
        scanner=scanner,
        source_name=SOURCE_NAME,
        settings=settings,
        conn=conn,
    )
    return app, hub, scanner


def run(host: str = "0.0.0.0", port: int = 8000) -> None:
    """生产入口：让 uvicorn 与 scanner.run() 共享同一事件循环。

    用 uvicorn.Server.serve()（async）内嵌进 asyncio.run，scanner 作为
    同 loop 的后台 task；进程收到中断时 stop scanner 并取消 task。
    """
    import asyncio
    import uvicorn

    app, _, scanner = build_app()

    async def main():
        scanner_task = asyncio.create_task(scanner.run())
        config = uvicorn.Config(
            app, host=host, port=port, loop="asyncio",
            backlog=2048,
            timeout_keep_alive=5,
            server_header=False,
            date_header=False,
        )
        server = uvicorn.Server(config)
        try:
            await server.serve()
        finally:
            scanner.stop()
            scanner_task.cancel()
            try:
                await scanner_task
            except (asyncio.CancelledError, Exception):
                pass

    asyncio.run(main())


if __name__ == "__main__":
    run()
