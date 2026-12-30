import json

import pytest
from langchain_core.messages import AIMessage

from erp_agent.agent import build_graph, run_task
from erp_agent.db import Product
from erp_agent.operations import local_langchain_tools
from erp_agent.scripted_llm import ScriptedChatModel, call


def graph_with(factory, script, **kw):
    return build_graph(ScriptedChatModel(script=script), local_langchain_tools(factory), **kw)


@pytest.mark.asyncio
async def test_agent_reads_then_reserves(factory):
    script = [
        AIMessage(content="", tool_calls=[call("get_order", "c1", order_id=1001)]),
        AIMessage(content="", tool_calls=[call("reserve_order", "c2", order_id=1001)]),
        AIMessage(content="Pedido 1001 reservado."),
    ]
    out = await run_task(graph_with(factory, script), "Reserve o pedido 1001")
    assert [c["name"] for c in out["tool_calls"]] == ["get_order", "reserve_order"]
    assert out["answer"] == "Pedido 1001 reservado."
    with factory() as s:
        assert s.get(Product, "CAD-100").stock == 2


@pytest.mark.asyncio
async def test_dry_run_blocks_writes(factory):
    script = [
        AIMessage(content="", tool_calls=[call("reserve_order", "c1", order_id=1001)]),
        AIMessage(content="Não reservei: modo dry-run."),
    ]
    graph = graph_with(factory, script)
    out = await run_task(graph, "Reserve o pedido 1001", dry_run=True)
    assert out["writes"] == 0
    with factory() as s:
        assert s.get(Product, "CAD-100").stock == 4


@pytest.mark.asyncio
async def test_write_limit_per_task(factory):
    script = [
        AIMessage(content="", tool_calls=[call("cancel_order", "c1", order_id=1001, reason="teste de limite"),
                                          call("cancel_order", "c2", order_id=1002, reason="teste de limite")]),
        AIMessage(content="Só um cancelamento foi permitido."),
    ]
    out = await run_task(graph_with(factory, script, max_writes=1), "Cancele 1001 e 1002")
    assert out["writes"] == 1


@pytest.mark.asyncio
async def test_business_error_is_returned_to_model(factory):
    model = ScriptedChatModel(script=[
        AIMessage(content="", tool_calls=[call("reserve_order", "c1", order_id=1002)]),
        AIMessage(content="Sem estoque de RX-200."),
    ])
    graph = build_graph(model, local_langchain_tools(factory))
    state = await graph.ainvoke({"messages": [("user", "Reserve 1002")], "dry_run": False, "writes_done": 0})
    tool_msg = state["messages"][2]
    assert "Estoque insuficiente" in json.loads(tool_msg.content)["erro"]


@pytest.mark.asyncio
async def test_claimed_write_that_never_ran_is_caught(factory):
    """O qwen3:4b respondeu "✅ Reservado" sem chamar reserve_order."""
    script = [
        AIMessage(content="", tool_calls=[call("get_order", "c1", order_id=1001)]),
        AIMessage(content="Tem estoque. Estou reservando o pedido."),
        AIMessage(content="ORDEM"),
        AIMessage(content="", tool_calls=[call("reserve_order", "c2", order_id=1001)]),
        AIMessage(content="Pedido 1001 reservado."),
    ]
    out = await run_task(graph_with(factory, script), "Reserve o pedido 1001 se houver estoque")
    assert out["writes"] == 1 and out["answer"] == "Pedido 1001 reservado."
    with factory() as s:
        assert s.get(Product, "CAD-100").stock == 2


@pytest.mark.asyncio
async def test_order_never_executed_is_reported(factory):
    script = [AIMessage(content="Falta estoque de RX-200."), AIMessage(content="ORDEM"), AIMessage(content="Nada a fazer.")]
    out = await run_task(graph_with(factory, script), "Dá para reservar o 1002?")
    assert out["writes"] == 0 and out["answer"] == "Nada foi gravado no ERP.\n\nFalta estoque de RX-200."


@pytest.mark.asyncio
async def test_question_keeps_its_answer(factory):
    script = [
        AIMessage(content="", tool_calls=[call("get_order", "c1", order_id=1003)]),
        AIMessage(content="O pedido 1003 está reservado."),
        AIMessage(content="PERGUNTA"),
    ]
    out = await run_task(graph_with(factory, script), "Qual o status do pedido 1003?")
    assert out["writes"] == 0 and out["answer"] == "O pedido 1003 está reservado."
