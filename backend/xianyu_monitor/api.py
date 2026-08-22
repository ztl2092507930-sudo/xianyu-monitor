from fastapi import FastAPI, WebSocket, HTTPException
from pydantic import BaseModel, Field

from xianyu_monitor.models import Task, TaskCreate, TaskUpdate
from xianyu_monitor.push import PushHub, _match_to_event


def create_app(*, task_repo, match_repo, health_repo, push_hub: PushHub, scanner=None, source_name: str = "default") -> FastAPI:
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

    @app.get("/matches")
    def list_matches(since: int = 0, limit: int = 100):
        # since：返回 id > since 的 match（0=全部）；负值按 0 处理。
        # limit：钳制到 [1, 200]，避免一次拉太多。
        if since < 0:
            since = 0
        if limit < 1:
            limit = 1
        if limit > 200:
            limit = 200
        # 复用 WS 事件格式（event_id=match id），App 可拿最大 event_id 作 WS 重连书签。
        return [_match_to_event(m) for m in match_repo.list_since(since, limit=limit)]

    @app.get("/health")
    def get_health():
        # 返回当前 source 的健康状态；HealthRepo.get 无记录时返回 ok。
        h = health_repo.get(source_name)
        return {"source": source_name, "state": h.state, "detail": h.detail}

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
