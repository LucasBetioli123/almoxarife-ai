"""Agente de operações em LangGraph.

Fluxo:  agente (LLM) --pede ferramentas--> guarda + execução --> agente ... --> conferência --> resposta final

A guarda fica fora do LLM: em modo dry-run nenhuma escrita é executada, e há um limite
de escritas por tarefa. A conferência pega o modelo que diz "reservei" sem ter chamado a ferramenta: se a
instrução era uma ordem e nada foi tentado, ele é cobrado uma vez. As regras de negócio continuam no ERP (erp.py)."""
from __future__ import annotations

import json
import os
import sys

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from .operations import WRITE_TOOLS

SYSTEM_PROMPT = """Você é um agente de operações de um ERP de equipamentos odontológicos.
Regras:
- Consulte os dados com as ferramentas antes de qualquer alteração. Nunca invente pedidos, valores ou estoque.
- Só altere um pedido quando a instrução pedir explicitamente.
- Se uma ferramenta devolver "erro" ou "bloqueado", explique o motivo e não tente contornar.
- Responda em português, de forma curta, citando os números de pedido e os valores que consultou."""

KIND_PROMPT = """Classifique a mensagem enviada a um sistema de pedidos.
ORDEM: manda fazer uma alteração (reservar, faturar, enviar, cancelar), mesmo com condição ou em tom educado.
PERGUNTA: quer apenas uma informação ou uma lista.
Responda só ORDEM ou PERGUNTA.

Mensagem: """

CHECK_PROMPT = """Você ainda não chamou nenhuma ferramenta de alteração, então nada mudou no ERP. \
Chame agora a ferramenta de alteração para cada pedido que atende à instrução. Se nenhum atende, explique por quê."""


class AgentState(MessagesState):
    dry_run: bool
    checked: bool
    writes_done: int


def tried_to_write(messages) -> bool:
    return any(c["name"] in WRITE_TOOLS for m in messages if isinstance(m, AIMessage) for c in m.tool_calls)


def build_graph(llm, tools, max_writes: int = 3):
    tool_node = ToolNode(tools, handle_tool_errors=True)
    model = llm.bind_tools(tools)

    async def agent(state: AgentState):
        response = await model.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])
        return {"messages": [response]}

    async def tools_with_guard(state: AgentState):
        last: AIMessage = state["messages"][-1]
        writes = state.get("writes_done", 0)
        allowed, blocked = [], []
        for call in last.tool_calls:
            reason = None
            if call["name"] in WRITE_TOOLS:
                if state.get("dry_run"):
                    reason = "modo dry-run: escrita não executada"
                elif writes >= max_writes:
                    reason = f"limite de {max_writes} escritas por tarefa atingido"
                else:
                    writes += 1
            if reason:
                blocked.append(ToolMessage(content=json.dumps({"bloqueado": reason}, ensure_ascii=False),
                                           tool_call_id=call["id"], name=call["name"]))
            else:
                allowed.append(call)
        executed = []
        if allowed:
            result = await tool_node.ainvoke({"messages": [AIMessage(content="", tool_calls=allowed)]})
            executed = result["messages"]
        return {"messages": [*executed, *blocked], "writes_done": writes}

    # shortcut: só cobra quando nenhuma escrita foi tentada; ordem cumprida pela metade não é detectada
    async def check(state: AgentState):
        kind = await llm.ainvoke([HumanMessage(KIND_PROMPT + state["messages"][0].content)])
        return {"messages": [HumanMessage(CHECK_PROMPT)] if "ORDEM" in kind.content.upper() else [], "checked": True}

    def route(state: AgentState):
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        return END if tried_to_write(state["messages"]) or state.get("checked") else "check"

    def after_check(state: AgentState):
        return "agent" if isinstance(state["messages"][-1], HumanMessage) else END

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools_with_guard)
    graph.add_node("check", check)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, {"tools": "tools", "check": "check", END: END})
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges("check", after_check, {"agent": "agent", END: END})
    return graph.compile()


async def run_task(graph, instruction: str, dry_run: bool = False, task_id: int | None = None,
                   recursion_limit: int = 20) -> dict:
    config = {
        "recursion_limit": recursion_limit,
        "run_name": "erp-ops-agent",
        "tags": ["erp-agent", "dry-run" if dry_run else "live"],
        "metadata": {"task_id": task_id},
    }
    state = await graph.ainvoke(
        {"messages": [HumanMessage(instruction)], "dry_run": dry_run, "writes_done": 0}, config=config)
    messages = state["messages"]
    calls = [{"name": c["name"], "args": c["args"]}
             for m in messages if isinstance(m, AIMessage) for c in m.tool_calls]
    answer = messages[-1].content
    asked = next((i for i, m in enumerate(messages) if i and isinstance(m, HumanMessage)), None)
    if asked and not tried_to_write(messages):  # cobrado e não gravou: quem avisa é o código, não o modelo
        answer = f"Nada foi gravado no ERP.\n\n{messages[asked - 1].content}"
    return {"answer": answer, "tool_calls": calls, "writes": state.get("writes_done", 0)}


def make_llm():
    """Qualquer API compatível com OpenAI: Ollama local, vLLM, OpenAI, Azure (via base_url)."""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "qwen3:4b-instruct"),
        base_url=os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1"),
        api_key=os.getenv("OPENAI_API_KEY", "ollama"),
        temperature=0,
    )


async def load_mcp_tools():
    """Sobe o servidor MCP do ERP como subprocesso (stdio) e carrega as ferramentas dele."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({
        "erp": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "erp_agent.mcp_server"],
            "env": {**os.environ, "ERP_ACTOR": "agent"},
        }
    })
    return await client.get_tools()
