"""手动冒烟：调真实 xianyu-cli 跑一次 health_check + search。

前置：
  pip install -e ".[xianyu]"
  python -m playwright install chromium
  xianyu login            # 浏览器登录，完成后回终端按 Enter 保存
  xianyu status           # 确认已登录（并核对 health_check 分类关键词）
运行：
  python -m xianyu_monitor.smoke_xianyu
"""

from xianyu_monitor.sources.xianyu_cli import XianyuCliItemSource


def main() -> None:
    src = XianyuCliItemSource()
    health = src.health_check()
    print(f"health: state={health.state} detail={health.detail}")
    items = src.search("测试", sort="newest")
    print(f"got {len(items)} items")
    for i in items[:5]:
        print(f"  id={i.id} price={i.price} title={i.title} url={i.url} image={i.image}")


if __name__ == "__main__":
    main()
