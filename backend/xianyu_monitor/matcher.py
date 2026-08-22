from xianyu_monitor.models import Item, Task


def match(item: Item, task: Task) -> bool:
    """判断 item 是否满足 task 规则：关键词命中 + 价格在区间内 + 排除词未命中。"""
    title = item.title.lower()
    if task.keyword.lower() not in title:
        return False
    if task.price_min is not None and item.price < task.price_min:
        return False
    if task.price_max is not None and item.price > task.price_max:
        return False
    for w in task.exclude_words:
        if w.lower() in title:
            return False
    return True
