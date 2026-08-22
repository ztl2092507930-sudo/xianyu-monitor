from xianyu_monitor.models import Health, Item


class FakeItemSource:
    """按 keyword 分批回放 Item 流；每次 search 返回下一批，循环到首批。"""

    def __init__(self, batches: dict[str, list[list[Item]]]):
        self._batches = batches
        self._idx: dict[str, int] = {}

    def search(self, keyword: str, *, sort: str = "newest") -> list[Item]:
        seq = self._batches.get(keyword)
        if not seq:
            return []
        i = self._idx.get(keyword, 0)
        batch = seq[i % len(seq)]
        self._idx[keyword] = i + 1
        return list(batch)

    def health_check(self) -> Health:
        return Health(state="ok")
