import asyncio
import time

from xianyu_monitor.config import Settings
from xianyu_monitor.matcher import match
from xianyu_monitor.models import Match
from xianyu_monitor.sources import ItemSource
from xianyu_monitor.store import TaskRepo, SeenRepo, MatchRepo


class Scanner:
    def __init__(
        self,
        source: ItemSource,
        task_repo: TaskRepo,
        seen_repo: SeenRepo,
        match_repo: MatchRepo,
        settings: Settings,
        on_match=None,
    ):
        self.source = source
        self.task_repo = task_repo
        self.seen_repo = seen_repo
        self.match_repo = match_repo
        self.settings = settings
        self.on_match = on_match
        self._stop = False
        self._silence_first = seen_repo.is_empty()

    def stop(self) -> None:
        self._stop = True

    async def run_once(self) -> None:
        silence = self._silence_first
        for task in self.task_repo.list_enabled():
            for item in self.source.search(task.keyword, sort="newest"):
                if not self.seen_repo.is_new(item.id):
                    continue
                if silence:
                    continue
                if match(item, task):
                    m = Match(
                        task_id=task.id,
                        item_id=item.id,
                        title=item.title,
                        price=item.price,
                        url=item.url,
                        image=item.image,
                        created_at=time.time(),
                    )
                    self.match_repo.insert(m)
                    if self.on_match:
                        self.on_match(m)
            await asyncio.sleep(self.settings.task_spacing)
        if silence:
            self._silence_first = False

    async def run(self) -> None:
        while not self._stop:
            await self.run_once()
            await asyncio.sleep(self.settings.scan_interval)
