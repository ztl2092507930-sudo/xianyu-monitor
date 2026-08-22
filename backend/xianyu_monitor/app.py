"""组合根：装配所有模块，提供 build_app() 与生产启动入口。

默认 source 是 FakeItemSource({})（搜索永远空，不触发真实闲鱼），
便于测试与安全启动。生产要切真实闲鱼，由调用方传入 XianyuCliItemSource。
"""

from xianyu_monitor.api import create_app
from xianyu_monitor.config import Settings
from xianyu_monitor.push import PushHub
from xianyu_monitor.scanner import Scanner
from xianyu_monitor.sources.fake import FakeItemSource
from xianyu_monitor.store import (
    get_connection, TaskRepo, SeenRepo, MatchRepo, HealthRepo,
)

SOURCE_NAME = "default"


def build_app(settings: Settings | None = None, source=None):
    """装配所有模块并返回 (app, push_hub, scanner)。

    source 可注入用于测试（默认 FakeItemSource({})，不触发真实闲鱼）。
    生产要切真实闲鱼，调用方传 XianyuCliItemSource()（需 [xianyu] extra）。
    """
    settings = settings or Settings()
    conn = get_connection(settings.db_path)
    task_repo = TaskRepo(conn)
    seen_repo = SeenRepo(conn)
    match_repo = MatchRepo(conn)
    health_repo = HealthRepo(conn)
    hub = PushHub(match_repo=match_repo)
    src = source if source is not None else FakeItemSource({})
    scanner = Scanner(
        source=src,
        task_repo=task_repo,
        seen_repo=seen_repo,
        match_repo=match_repo,
        settings=settings,
        on_match=hub.broadcast,        # async，scanner.run_once 会 await
        health_repo=health_repo,
        on_health=lambda h: None,     # P3 不推健康事件
        source_name=SOURCE_NAME,
    )
    app = create_app(
        task_repo=task_repo,
        match_repo=match_repo,
        health_repo=health_repo,
        push_hub=hub,
        scanner=scanner,
        source_name=SOURCE_NAME,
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
        config = uvicorn.Config(app, host=host, port=port, loop="asyncio")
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
