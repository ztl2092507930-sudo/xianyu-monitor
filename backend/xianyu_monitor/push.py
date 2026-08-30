from xianyu_monitor.models import Match, User


def _match_to_event(m: Match) -> dict:
    """把 Match 序列化为给 App 的事件 dict；id 字段重命名为 event_id。"""
    return {
        "event_id": m.id,
        "task_id": m.task_id,
        "item_id": m.item_id,
        "title": m.title,
        "price": m.price,
        "url": m.url,
        "image": m.image,
        "created_at": m.created_at,
        "owner_id": m.owner_id,
        "owner_username": m.owner_username,
    }


class PushHub:
    """管理 WebSocket 连接池，广播命中事件，支持 last_event_id 续传。"""

    def __init__(self, match_repo=None):
        self._clients: dict = {}
        self._match_repo = match_repo

    async def connect(self, ws, user: User, filter_owner: int | None = None, last_event_id: int = 0) -> None:
        await ws.accept()
        self._clients[ws] = {"user": user, "filter_owner": filter_owner}
        if self._match_repo and last_event_id > 0:
            owner_param = filter_owner if filter_owner is not None else None
            for m in self._match_repo.list(since=last_event_id, limit=100, owner_id=owner_param):
                await ws.send_json(_match_to_event(m))

    def disconnect(self, ws) -> None:
        self._clients.pop(ws, None)

    async def broadcast(self, match: Match) -> None:
        event = _match_to_event(match)
        dead = []
        for ws, info in list(self._clients.items()):
            try:
                filter_owner = info.get("filter_owner")
                if filter_owner is None or filter_owner == match.owner_id:
                    await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.pop(ws, None)

    async def broadcast_scan(self, next_interval: int) -> None:
        """扫描完成后广播下次间隔（秒），前端据此重置倒计时。"""
        event = {"type": "scan_complete", "next_interval": next_interval}
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.pop(ws, None)
