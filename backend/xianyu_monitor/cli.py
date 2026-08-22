import asyncio

from xianyu_monitor.config import Settings
from xianyu_monitor.models import Item, Task
from xianyu_monitor.scanner import Scanner
from xianyu_monitor.sources.fake import FakeItemSource
from xianyu_monitor.store import get_connection, TaskRepo, SeenRepo, MatchRepo

KEYWORD = "佳能 EOS R6"


def _build_demo_source() -> FakeItemSource:
    return FakeItemSource({
        KEYWORD: [
            [
                Item(id="a1", title="佳能 EOS R6 套机 95新", price=9500, url="https://x/a1"),
                Item(id="a2", title="回收 佳能 EOS R6", price=100, url="https://x/a2"),
            ],
            [
                Item(id="a3", title="佳能 EOS R6 机身 99新", price=9000, url="https://x/a3"),
            ],
        ],
    })


def main() -> None:
    conn = get_connection(":memory:")
    task_repo = TaskRepo(conn)
    seen_repo = SeenRepo(conn)
    match_repo = MatchRepo(conn)
    task_repo.upsert(Task(keyword=KEYWORD, price_min=8000, price_max=12000,
                          exclude_words=["回收", "求购"]))

    source = _build_demo_source()
    settings = Settings(db_path=":memory:", scan_interval=0.1, task_spacing=0)

    def on_match(m):
        print(f"[MATCH] task={m.task_id} item={m.item_id} price={m.price} {m.title} -> {m.url}")

    scanner = Scanner(source, task_repo, seen_repo, match_repo, settings, on_match=on_match)

    print("第1轮（冷启动静默，仅标记已见）")
    asyncio.run(scanner.run_once())
    print("第2轮（a3 新上架且命中 -> 推送）")
    asyncio.run(scanner.run_once())
    print("第3轮（循环回 a1/a2，均已见 -> 无推送）")
    asyncio.run(scanner.run_once())
    print("已落库命中：", [m.item_id for m in match_repo.list_since(0)])


if __name__ == "__main__":
    main()
