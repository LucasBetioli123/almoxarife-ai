import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from erp_agent.agent import build_graph
from erp_agent.api import create_app
from erp_agent.operations import local_langchain_tools
from erp_agent.scripted_llm import ScriptedChatModel, call
from erp_agent.task_queue import MAX_ATTEMPTS, TaskQueue
from erp_agent.worker import process_one


def test_api_enqueue_and_get(factory):
    client = TestClient(create_app(factory))
    r = client.post("/tasks", json={"instruction": "Liste os pedidos novos", "dry_run": True})
    assert r.status_code == 202
    task_id = r.json()["id"]
    assert client.get(f"/tasks/{task_id}").json()["status"] == "pending"
    assert client.get("/tasks/999").status_code == 404


def test_api_key(factory, monkeypatch):
    monkeypatch.setenv("API_KEY", "segredo")
    client = TestClient(create_app(factory))
    assert client.post("/tasks", json={"instruction": "Liste pedidos"}).status_code == 401
    ok = client.post("/tasks", json={"instruction": "Liste pedidos"}, headers={"x-api-key": "segredo"})
    assert ok.status_code == 202


@pytest.mark.asyncio
async def test_worker_completes_task(factory):
    queue = TaskQueue(factory)
    task_id = queue.enqueue("Qual o status do pedido 1003?")
    model = ScriptedChatModel(script=[
        AIMessage(content="", tool_calls=[call("get_order", "c1", order_id=1003)]),
        AIMessage(content="O pedido 1003 está reservado."),
    ])
    graph = build_graph(model, local_langchain_tools(factory))
    assert await process_one(queue, graph) is True
    task = queue.get(task_id)
    assert task.status == "done"
    assert task.tool_calls == [{"name": "get_order", "args": {"order_id": 1003}}]
    assert await process_one(queue, graph) is False  # fila vazia


@pytest.mark.asyncio
async def test_failed_task_is_retried_then_marked_failed(factory):
    queue = TaskQueue(factory)
    task_id = queue.enqueue("tarefa que quebra")
    graph = build_graph(ScriptedChatModel(script=[]), local_langchain_tools(factory))
    for _ in range(MAX_ATTEMPTS):
        await process_one(queue, graph)
    task = queue.get(task_id)
    assert task.status == "failed"
    assert task.attempts == MAX_ATTEMPTS
    assert "roteiro" in task.error
