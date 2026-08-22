from xianyu_monitor.models import Match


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
    }


class PushHub:
    """管理 WebSocket 连接池，广播命中事件，支持 last_event_id 续传。"""

    def __init__(self, match_repo=None):
        self._clients: set = set()
        self._match_repo = match_repo

    async def connect(self, ws, last_event_id: int = 0) -> None:
        await ws.accept()
        self._clients.add(ws)
        if self._match_repo and last_event_id > 0:
            for m in self._match_repo.list_since(last_event_id, limit=100):
                await ws.send_json(_match_to_event(m))

    def disconnect(self, ws) -> None:
        self._clients.discard(ws)

    async def broadcast(self, match: Match) -> None:
        event = _match_to_event(match)
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)
