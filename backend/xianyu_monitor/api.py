from fastapi import FastAPI, WebSocket, HTTPException
from pydantic import BaseModel, Field

from xianyu_monitor.models import Task, TaskCreate, TaskUpdate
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

    @app.post("/tasks", status_code=201)
    def create_task(body: TaskCreate):
        task = Task(
            keyword=body.keyword,
            price_min=body.price_min,
            price_max=body.price_max,
            exclude_words=body.exclude_words,
            enabled=body.enabled,
        )
        new_id = task_repo.upsert(task)
        task.id = new_id
        return _task_to_dict(task)

    @app.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int):
        existing = [t for t in task_repo.list_all() if t.id == task_id]
        if not existing:
            raise HTTPException(status_code=404, detail="task not found")
        task_repo.delete(task_id)
        return None

    @app.patch("/tasks/{task_id}")
    def patch_task(task_id: int, body: TaskUpdate):
        existing = next((t for t in task_repo.list_all() if t.id == task_id), None)
        if existing is None:
            raise HTTPException(status_code=404, detail="task not found")
        # exclude_unset=True：仅应用请求中显式提供的字段；
        # 未提供=保留原值，显式 null=清空该字段。
        for k, v in body.model_dump(exclude_unset=True).items():
            setattr(existing, k, v)
        task_repo.upsert(existing)
        return _task_to_dict(existing)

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
