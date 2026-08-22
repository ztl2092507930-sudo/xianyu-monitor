import asyncio
import inspect
import time

from xianyu_monitor.config import Settings
from xianyu_monitor.matcher import match
from xianyu_monitor.models import Health, Match
from xianyu_monitor.sources import ItemSource
from xianyu_monitor.store import TaskRepo, SeenRepo, MatchRepo, HealthRepo


class Scanner:
    def __init__(
        self,
        source: ItemSource,
        task_repo: TaskRepo,
        seen_repo: SeenRepo,
        match_repo: MatchRepo,
        settings: Settings,
        on_match=None,
        health_repo: HealthRepo | None = None,
        on_health=None,
        source_name: str = "default",
    ):
        self.source = source
        self.task_repo = task_repo
        self.seen_repo = seen_repo
        self.match_repo = match_repo
        self.settings = settings
        self.on_match = on_match
        self.health_repo = health_repo
        self.on_health = on_health
        self.source_name = source_name
        self._stop = False
        self._silence_first = seen_repo.is_empty()
        self._fail_count = 0
        self._empty_streak = 0
        self._source_stopped = False

    def stop(self) -> None:
        self._stop = True

    def _emit_health(self, health: Health) -> None:
        if self.on_health:
            self.on_health(health)

    async def run_once(self) -> None:
        # 停源后每轮先做健康复核，OK 则自动恢复
        if self._source_stopped:
            health = self.source.health_check()
            if health.state == "ok":
                self._source_stopped = False
                self._fail_count = 0
                if self.health_repo:
                    self.health_repo.record(self.source_name, health, 0)
                self._emit_health(health)
            else:
                self._emit_health(health)
                return

        silence = self._silence_first
        for task in self.task_repo.list_enabled():
            try:
                items = self.source.search(task.keyword, sort="newest")
            except Exception as e:
                self._fail_count += 1
                if self.health_repo:
                    self.health_repo.inc_fail(self.source_name, "down", str(e))
                if self._fail_count >= self.settings.fail_threshold:
                    self._source_stopped = True
                    self._emit_health(Health(state="down", detail=f"fail threshold reached: {e}"))
                else:
                    self._emit_health(Health(state="down", detail=str(e)))
                await asyncio.sleep(self.settings.task_spacing)
                continue

            # search 成功
            if self._fail_count:
                self._fail_count = 0
                self._emit_health(Health(state="ok", detail="recovered"))
            if self.health_repo:
                self.health_repo.record(self.source_name, Health(state="ok"), 0)

            if not items:
                self._empty_streak += 1
                if self._empty_streak >= self.settings.empty_streak_threshold:
                    health = self.source.health_check()
                    if health.state != "ok":
                        self._source_stopped = True
                        self._emit_health(health)
                        if self.health_repo:
                            self.health_repo.record(self.source_name, health, self._fail_count)
                        break
                    self._empty_streak = 0
            else:
                self._empty_streak = 0

            for item in items:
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
                        result = self.on_match(m)
                        if inspect.isawaitable(result):
                            await result
            await asyncio.sleep(self.settings.task_spacing)
        if silence:
            self._silence_first = False

    async def run(self) -> None:
        while not self._stop:
            await self.run_once()
            await asyncio.sleep(self.settings.scan_interval)
