import asyncio
import inspect
import random
import time
from dataclasses import dataclass, field

from xianyu_monitor.config import Settings
from xianyu_monitor.matcher import match
from xianyu_monitor.models import Health, MatchedEvent, Task
from xianyu_monitor.sources import ItemSource
from xianyu_monitor.store import TaskRepo, SeenRepo, MatchRepo, HealthRepo


@dataclass
class ScanUnit:
    keyword: str
    price_min: int | None
    price_max: int | None
    members: list[Task]


@dataclass
class _AccountSlot:
    """一个扫描账号的状态槽：独立 source + 独立风控/退避计数。"""
    name: str
    source: ItemSource
    storage_path: str = ""           # 用户绑定号：对应 storage-state.json 路径（换绑检测用）
    captcha_backoff: float = 0.0     # RGV587 风控退避秒数（0=未触发）
    captcha_backoff_deadline: float = 0.0  # 绝对时间戳：退避到期时刻
    stopped: bool = False            # 连续失败达阈值的停源标记
    fail_count: int = 0


# 扫描档位 → 隔多少轮扫一次（fast=每轮 / normal=隔轮 / eco=每3轮）
_TIER_EVERY = {"fast": 1, "normal": 2, "eco": 3}
_TIER_ORDER = {"eco": 0, "normal": 1, "fast": 2}


def _build_scan_units(tasks: list[Task]) -> list[ScanUnit]:
    groups: dict[tuple[str, int | None, int | None], list[Task]] = {}
    for task in tasks:
        key = (task.keyword, task.price_min, task.price_max)
        if key not in groups:
            groups[key] = []
        groups[key].append(task)
    return [
        ScanUnit(keyword=k, price_min=pmin, price_max=pmax, members=mems)
        for (k, pmin, pmax), mems in groups.items()
    ]


class Scanner:
    def __init__(
        self,
        task_repo: TaskRepo,
        seen_repo: SeenRepo,
        match_repo: MatchRepo,
        settings: Settings,
        on_match=None,
        health_repo: HealthRepo | None = None,
        on_health=None,
        source_name: str = "default",
        on_scan=None,
        users_repo=None,
        *,
        source: ItemSource | None = None,
        sources: list[tuple[str, ItemSource]] | None = None,
    ):
        self.task_repo = task_repo
        self.seen_repo = seen_repo
        self.match_repo = match_repo
        self.settings = settings
        self.on_match = on_match
        self.health_repo = health_repo
        self.on_health = on_health
        self.source_name = source_name
        self.on_scan = on_scan
        self.users_repo = users_repo
        self._stop = False
        self._silence_first = seen_repo.is_empty()
        self._empty_streak = 0
        self._round_no = 0

        # 组装账号池：兼容旧接口（传单个 source 时包装成 1 个账号槽）
        slots: list[_AccountSlot] = []
        if sources:
            for name, src in sources:
                slots.append(_AccountSlot(name=name, source=src))
        if not slots and source is not None:
            slots.append(_AccountSlot(name=source_name, source=source))
        self._slots = slots
        self._round_robin_idx = 0  # 轮询分配下标

        # 用户自有闲鱼号专属槽：owner_id → slot（懒加载，独立风控隔离）
        self._user_slots: dict[int, _AccountSlot] = {}

    # ─────────── 账号池调度 ───────────

    def _pick_slot(self) -> _AccountSlot | None:
        """从池子中挑一个当前可用的账号：轮询优先，跳过停源/正在 RGV587 冷却的。"""
        if not self._slots:
            return None
        n = len(self._slots)
        for i in range(n):
            idx = (self._round_robin_idx + i) % n
            s = self._slots[idx]
            if s.stopped:
                continue
            if s.captcha_backoff > 0 and time.time() < s.captcha_backoff_deadline:
                continue
            self._round_robin_idx = (idx + 1) % n
            return s
        # 所有号都在停/冷却：兜底取任意一个让它有机会探测恢复
        idx = self._round_robin_idx % n
        self._round_robin_idx = (idx + 1) % n
        return self._slots[idx]

    def _any_slot_ok(self) -> bool:
        for s in [*self._slots, *self._user_slots.values()]:
            if s.stopped:
                continue
            if s.captcha_backoff > 0 and time.time() < s.captcha_backoff_deadline:
                continue
            return True
        return False

    # ─────────── 用户自有号（专属槽）调度 ───────────

    def _owner_bindings(self) -> dict[int, str]:
        """owner_id → 该用户绑定的 storage-state 路径（仅含已绑定用户）。"""
        if self.users_repo is None:
            return {}
        try:
            return {
                u.id: u.xianyu_storage_state
                for u in self.users_repo.list()
                if u.id is not None and u.xianyu_storage_state
            }
        except Exception:
            return {}

    def _owner_tiers(self) -> dict[int, str]:
        if self.users_repo is None:
            return {}
        try:
            return {
                u.id: (u.scan_tier or "normal")
                for u in self.users_repo.list()
                if u.id is not None
            }
        except Exception:
            return {}

    def _get_user_slot(self, owner_id: int, storage_path: str) -> _AccountSlot | None:
        """取（或懒建）用户专属扫描槽；换绑时自动重建，解绑时由调用方清理。"""
        slot = self._user_slots.get(owner_id)
        if slot is not None and slot.storage_path == storage_path:
            return slot
        try:
            from xianyu_monitor.sources.mtop_http import MtopHttpItemSource
            src = MtopHttpItemSource(storage_state=storage_path)
        except Exception as e:
            self._emit_health(Health(
                state="down",
                detail=f"[user:{owner_id}] 绑定号 source 构建失败: {e}",
            ))
            return None
        slot = _AccountSlot(name=f"user:{owner_id}", source=src,
                            storage_path=storage_path)
        self._user_slots[owner_id] = slot
        return slot

    def _slot_ready(self, slot: _AccountSlot) -> bool:
        """槽位当前是否可用（未停源且不在风控冷却）。"""
        if slot.stopped:
            return False
        if slot.captcha_backoff > 0 and time.time() < slot.captcha_backoff_deadline:
            return False
        return True

    def _worst_captcha_backoff(self) -> float:
        """整轮退避：取系统账号池中剩余退避的最大值（用户专属号不拖慢全局节奏）。"""
        now = time.time()
        worst = 0.0
        for s in self._slots:
            if s.captcha_backoff > 0 and time.time() < s.captcha_backoff_deadline:
                remain = s.captcha_backoff_deadline - now
                if remain > worst:
                    worst = remain
        return worst

    def stop(self) -> None:
        self._stop = True

    def _emit_health(self, health: Health) -> None:
        if self.on_health:
            self.on_health(health)

    # ─────────── 单轮扫描 ───────────

    async def run_once(self) -> None:
        self._round_no += 1

        # 同步用户绑定关系：解绑的用户清掉专属槽
        bindings = self._owner_bindings()
        for uid in list(self._user_slots):
            if uid not in bindings:
                self._user_slots.pop(uid, None)

        all_slots = [*self._slots, *self._user_slots.values()]

        # 对处于 stopped 状态的号做健康探测：恢复就重启用
        for slot in all_slots:
            if slot.stopped:
                def _hc(s=slot):
                    return s.source.health_check()
                health = await asyncio.to_thread(_hc)
                if health.state == "ok":
                    slot.stopped = False
                    slot.fail_count = 0
                    if self.health_repo:
                        self.health_repo.record(slot.name, health, 0)
                    self._emit_health(health)
                else:
                    self._emit_health(health)
            # 退避到期自动归零；归零前重载磁盘 cookie——浏览器侧滑块验证
            # 颁发的新 x5sec 写在 storage-state.json 里，重试前必须带上
            if slot.captcha_backoff > 0 and time.time() >= slot.captcha_backoff_deadline:
                reload = getattr(slot.source, "reload_cookies", None)
                if callable(reload):
                    try:
                        ok = reload()
                        if ok:
                            self._emit_health(Health(
                                state="ok",
                                detail=f"[{slot.name}] cookies reloaded from disk after captcha backoff",
                            ))
                    except Exception:
                        pass
                slot.captcha_backoff = 0.0
                slot.captcha_backoff_deadline = 0.0

        if not all_slots:
            return
        if not self._any_slot_ok():
            return  # 所有号都在停摆中，本轮不扫

        silence = self._silence_first
        round_start = time.time()
        cutoff = time.time() - self.settings.user_inactive_days * 86400.0
        tasks = self.task_repo.list_enabled(active_cutoff=cutoff)

        # 按账号归属拆分：绑定了自有号的用户任务走专属槽，其余进系统池
        # （同关键词跨「绑定/未绑定」不再合并：两边用不同账号各自扫，风险隔离优先）
        owner_tiers = self._owner_tiers()
        pool_tasks: list[Task] = []
        bound_tasks: dict[int, list[Task]] = {}
        for t in tasks:
            if t.owner_id in bindings:
                bound_tasks.setdefault(t.owner_id, []).append(t)
            else:
                pool_tasks.append(t)

        def _unit_tier(members: list[Task]) -> str:
            """合并 unit 的有效档位 = 成员中最快的档位（保证任何成员的时效承诺）。"""
            return max(
                (owner_tiers.get(m.owner_id, "normal") for m in members),
                key=lambda x: _TIER_ORDER.get(x, 1),
                default="normal",
            )

        def _tier_due(tier: str) -> bool:
            every = _TIER_EVERY.get(tier, 2)
            return every <= 1 or (self._round_no % every) == 1

        # 计划本轮要扫的 (unit, 专属槽或None)；系统池 unit 由轮询挑号
        plan: list[tuple[ScanUnit, _AccountSlot | None]] = []
        for unit in _build_scan_units(pool_tasks):
            if _tier_due(_unit_tier(unit.members)):
                plan.append((unit, None))
        for owner_id, ts in bound_tasks.items():
            slot = self._get_user_slot(owner_id, bindings[owner_id])
            if slot is None:
                continue
            for unit in _build_scan_units(ts):
                if _tier_due(_unit_tier(unit.members)):
                    plan.append((unit, slot))

        for unit, fixed_slot in plan:
            if fixed_slot is not None:
                # 用户自己的号：冷却/停源时本轮跳过该用户的任务（不占用系统池）
                if not self._slot_ready(fixed_slot):
                    continue
                slot = fixed_slot
            else:
                slot = self._pick_slot()
                if slot is None:
                    break

            def _search(s=slot, kw=unit.keyword):
                return s.source.search(kw, sort="newest")
            try:
                items = await asyncio.to_thread(_search)
            except Exception as e:
                msg = str(e)
                if "RGV587" in msg:
                    # 该号单独进入指数退避，其他号继续跑
                    prev = slot.captcha_backoff or 600.0
                    slot.captcha_backoff = min(3600.0, max(600.0, prev * 2))
                    slot.captcha_backoff_deadline = time.time() + slot.captcha_backoff
                    slot.stopped = False
                    slot.fail_count = 0
                    if self.health_repo:
                        self.health_repo.record(
                            slot.name,
                            Health(state="captcha", detail=msg[:200]),
                            0,
                        )
                    self._emit_health(Health(state="captcha", detail=f"[{slot.name}] {msg}"))
                    continue  # 换下一个号继续扫剩下的 unit（不 return）
                slot.fail_count += 1
                if self.health_repo:
                    self.health_repo.inc_fail(slot.name, "down", str(e))
                if slot.fail_count >= self.settings.fail_threshold:
                    slot.stopped = True
                    self._emit_health(Health(
                        state="down",
                        detail=f"[{slot.name}] fail threshold reached: {e}",
                    ))
                else:
                    self._emit_health(Health(state="down", detail=f"[{slot.name}] {e}"))
                await asyncio.sleep(self.settings.task_spacing + random.uniform(3, 10))
                continue

            # 成功：重置该号失败/退避
            if slot.fail_count:
                slot.fail_count = 0
                self._emit_health(Health(state="ok", detail=f"[{slot.name}] recovered"))
            if slot.captcha_backoff:
                slot.captcha_backoff = 0.0
                slot.captcha_backoff_deadline = 0.0
            if self.health_repo:
                self.health_repo.record(slot.name, Health(state="ok"), 0)

            if not items:
                self._empty_streak += 1
                if self._empty_streak >= self.settings.empty_streak_threshold:
                    def _hc_slot(s=slot):
                        return s.source.health_check()
                    health = await asyncio.to_thread(_hc_slot)
                    if health.state != "ok":
                        slot.stopped = True
                        self._emit_health(health)
                        if self.health_repo:
                            self.health_repo.record(slot.name, health, slot.fail_count)
                        break
                    self._empty_streak = 0
            else:
                self._empty_streak = 0

            for item in items:
                first = self.seen_repo.first_seen_at(item.id)
                if first is not None and first < round_start:
                    continue  # 历史旧商品，更早轮次已处理过
                # （first >= round_start = 本轮刚被其他账号 unit 标记：
                #   仍要对本 unit 成员做匹配，避免绑定号/系统池同关键词时丢匹配）
                if silence:
                    self.seen_repo.mark(item.id)
                    continue
                for task in unit.members:
                    if task.id is None:
                        continue
                    if match(item, task):
                        result = self.match_repo.record(
                            owner_id=task.owner_id,
                            task_id=task.id,
                            item_id=item.id,
                            title=item.title,
                            price=item.price,
                            url=item.url,
                            image=item.image,
                        )
                        if result is not None:
                            if self.on_match:
                                cb = self.on_match(result)
                                if inspect.isawaitable(cb):
                                    await cb
                self.seen_repo.mark(item.id)
            if items:
                active_ids = [item.id for item in items]
                for task in unit.members:
                    if task.id is not None:
                        self.match_repo.archive_missing(task.id, active_ids)
            await asyncio.sleep(self.settings.task_spacing + random.uniform(3, 10))
        if silence:
            self._silence_first = False

    # ─────────── 主循环 ───────────

    async def run(self) -> None:
        # 启动时先同步一次系统账号槽的健康状态（to_thread 不阻塞事件循环）。
        # 否则 /health 在首次扫描前没有任何记录，前端永远看到 "all sources healthy"。
        try:
            for slot in self._slots:
                def _hc(s=slot):
                    return s.source.health_check()
                health = await asyncio.to_thread(_hc)
                if self.health_repo:
                    self.health_repo.record(slot.name, health, 0)
        except Exception:
            pass

        while not self._stop:
            t0 = time.monotonic()
            await self.run_once()
            elapsed = time.monotonic() - t0
            worst_backoff = self._worst_captcha_backoff()
            if worst_backoff > 0:
                # 有号在退避：按“取退避 + 随机偏移”算下一次间隔
                actual_interval = max(600.0, worst_backoff + random.uniform(-60, 120))
            else:
                base = self.settings.scan_interval
                actual_interval = max(60.0, base * random.uniform(0.8, 1.2))
            next_interval = int(elapsed) + int(actual_interval)
            if self.on_scan:
                try:
                    await self.on_scan(next_interval)
                except Exception:
                    pass
            await asyncio.sleep(actual_interval)
