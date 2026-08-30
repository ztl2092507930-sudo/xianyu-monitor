import time
from xianyu_monitor.models import Item, Task


def match(item: Item, task: Task) -> bool:
    """判断 item 是否满足 task 规则：关键词命中 + 价格在区间内 + 排除词未命中。

    关键词按空格拆分为多个 token，每个 token 独立在标题中做子串匹配，
    所有 token 必须命中（AND 语义）。
    例如 "固态硬盘 512 nvme" 要求标题同时包含 "固态硬盘"、"512"、"nvme"，
    但不要求它们在标题中连续出现。
    """
    title = item.title.lower()
    tokens = [t.strip().lower() for t in task.keyword.split() if t.strip()]
    if not tokens:
        return False
    for token in tokens:
        if token not in title:
            return False
    if task.price_min is not None and item.price < task.price_min:
        return False
    if task.price_max is not None and item.price > task.price_max:
        return False
    for w in task.exclude_words:
        if w.strip() and w.lower() in title:
            return False
    # 上架时间过滤：只匹配最近 max_age_days 天上架的商品
    if task.max_age_days is not None and item.published_at is not None:
        age_days = (time.time() - item.published_at) / 86400.0
        if age_days > task.max_age_days:
            return False
    return True
