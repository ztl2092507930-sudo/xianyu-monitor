from fastapi import FastAPI, WebSocket

from xianyu_monitor.push import PushHub


def create_app(*, task_repo, match_repo, health_repo, push_hub: PushHub, scanner=None) -> FastAPI:
    app = FastAPI(title="xianyu-monitor")

    def _task_to_dict(t):
        return {
            "id": t.id,
            "keyword": t.keyword,
            "price_min": t.price_min,
            "price_max": t.price_max,
            "exclude_words": t.exclude_words,
            "enabled": t.enabled,
        }

    @app.get("/tasks")
    def list_tasks():
        return [_task_to_dict(t) for t in task_repo.list_all()]

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        last_event_id = 0
        raw = ws.query_params.get("last_event_id")
        if raw:
            try:
                last_event_id = int(raw)
            except ValueError:
                last_event_id = 0
        await push_hub.connect(ws, last_event_id)
        try:
            while True:
                await ws.receive_text()
        except Exception:
            push_hub.disconnect(ws)

    return app
