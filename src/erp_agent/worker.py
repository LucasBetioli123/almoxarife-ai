"""Worker: consome a fila e executa o agente.

    python -m erp_agent.worker
"""
from __future__ import annotations

import asyncio
import logging
import os

from .agent import build_graph, load_mcp_tools, make_llm, run_task
from .db import init_db, make_engine, make_session_factory, seed
from .operations import local_langchain_tools
from .task_queue import TaskQueue

log = logging.getLogger("erp_agent.worker")


async def process_one(queue: TaskQueue, graph) -> bool:
    task = queue.claim()
    if task is None:
        return False
    log.info("tarefa %s: %s", task.id, task.instruction[:80])
    try:
        out = await run_task(graph, task.instruction, dry_run=task.dry_run, task_id=task.id)
        queue.complete(task.id, out["answer"], out["tool_calls"])
        log.info("tarefa %s concluída (%d chamadas de ferramenta)", task.id, len(out["tool_calls"]))
    except Exception as exc:  # o erro fica salvo na tarefa e ela volta para a fila
        log.exception("tarefa %s falhou", task.id)
        queue.fail(task.id, f"{type(exc).__name__}: {exc}")
    return True


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = make_engine()
    init_db(engine)
    factory = make_session_factory(engine)
    with factory() as s:
        seed(s)
    tools = await load_mcp_tools() if os.getenv("TOOLS_VIA_MCP", "1") == "1" else local_langchain_tools(factory)
    graph = build_graph(make_llm(), tools, max_writes=int(os.getenv("MAX_WRITES_PER_TASK", "3")))
    queue = TaskQueue(factory)
    poll = float(os.getenv("POLL_SECONDS", "1.0"))
    log.info("worker pronto, %d ferramentas", len(tools))
    while True:
        if not await process_one(queue, graph):
            await asyncio.sleep(poll)


if __name__ == "__main__":
    asyncio.run(main())
