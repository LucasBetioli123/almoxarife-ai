"""Fila de tarefas no PostgreSQL.

Vários workers podem consumir ao mesmo tempo: `FOR UPDATE SKIP LOCKED` garante que cada
tarefa é pega por um só. Em SQLite (testes) a cláusula é ignorada e o comportamento é o mesmo
com um worker."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .db import AgentTask, utcnow

MAX_ATTEMPTS = 3


class TaskQueue:
    def __init__(self, session_factory: sessionmaker[Session]):
        self.sf = session_factory

    def enqueue(self, instruction: str, dry_run: bool = False) -> int:
        with self.sf() as s:
            task = AgentTask(instruction=instruction, dry_run=dry_run)
            s.add(task)
            s.commit()
            return task.id

    def claim(self) -> AgentTask | None:
        with self.sf() as s:
            task = s.scalars(
                select(AgentTask)
                .where(AgentTask.status == "pending")
                .order_by(AgentTask.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).first()
            if task is None:
                return None
            task.status = "running"
            task.attempts += 1
            task.started_at = utcnow()
            s.commit()
            return task

    def complete(self, task_id: int, result: str, tool_calls: list) -> None:
        with self.sf() as s:
            task = s.get(AgentTask, task_id)
            task.status, task.result, task.tool_calls, task.finished_at = "done", result, tool_calls, utcnow()
            s.commit()

    def fail(self, task_id: int, error: str) -> None:
        """Devolve para a fila até MAX_ATTEMPTS; depois marca como failed."""
        with self.sf() as s:
            task = s.get(AgentTask, task_id)
            task.error = error[:2000]
            task.status = "pending" if task.attempts < MAX_ATTEMPTS else "failed"
            if task.status == "failed":
                task.finished_at = utcnow()
            s.commit()

    def get(self, task_id: int) -> AgentTask | None:
        with self.sf() as s:
            return s.get(AgentTask, task_id)
