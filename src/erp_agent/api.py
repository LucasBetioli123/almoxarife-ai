"""API HTTP: recebe tarefas (de um sistema, do n8n, de um humano) e devolve o resultado.

    uvicorn erp_agent.api:create_app --factory --port 8000
"""
from __future__ import annotations

import os

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .db import init_db, make_engine, make_session_factory, seed
from .task_queue import TaskQueue


class TaskIn(BaseModel):
    instruction: str = Field(min_length=5, max_length=2000)
    dry_run: bool = False


class TaskOut(BaseModel):
    id: int
    status: str
    instruction: str
    dry_run: bool
    attempts: int
    result: str | None = None
    tool_calls: list | None = None
    error: str | None = None


def create_app(session_factory=None) -> FastAPI:
    if session_factory is None:
        engine = make_engine()
        init_db(engine)
        session_factory = make_session_factory(engine)
        with session_factory() as s:
            seed(s)
    queue = TaskQueue(session_factory)
    api_key = os.getenv("API_KEY")

    def auth(x_api_key: str | None = Header(default=None)):
        if api_key and x_api_key != api_key:
            raise HTTPException(status_code=401, detail="API key inválida")

    app = FastAPI(title="ERP Ops Agent", version="0.1.0")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/tasks", status_code=202, response_model=TaskOut, dependencies=[Depends(auth)])
    def create_task(body: TaskIn):
        task_id = queue.enqueue(body.instruction, body.dry_run)
        return _out(queue.get(task_id))

    @app.get("/tasks/{task_id}", response_model=TaskOut, dependencies=[Depends(auth)])
    def get_task(task_id: int):
        task = queue.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="tarefa não encontrada")
        return _out(task)

    return app


def _out(t) -> TaskOut:
    return TaskOut(id=t.id, status=t.status, instruction=t.instruction, dry_run=t.dry_run, attempts=t.attempts,
                   result=t.result, tool_calls=t.tool_calls, error=t.error)

