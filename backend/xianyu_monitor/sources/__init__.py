from typing import Protocol

from xianyu_monitor.models import Item


class ItemSource(Protocol):
    def search(self, keyword: str, *, sort: str = "newest") -> list[Item]:
        ...
