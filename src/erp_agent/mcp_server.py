"""Servidor MCP do ERP. Qualquer cliente MCP (o agente, Claude Desktop, um IDE) pode usar
as mesmas ferramentas.

    python -m erp_agent.mcp_server            # stdio
    MCP_TRANSPORT=streamable-http python -m erp_agent.mcp_server
"""
from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from .db import init_db, make_engine, make_session_factory, seed
from .operations import make_operations


def build_server() -> FastMCP:
    engine = make_engine()
    init_db(engine)
    factory = make_session_factory(engine)
    if os.getenv("ERP_SEED", "1") == "1":
        with factory() as s:
            seed(s)
    server = FastMCP("erp", instructions="Ferramentas de consulta e operação de pedidos e estoque do ERP.")
    for fn in make_operations(factory, actor=os.getenv("ERP_ACTOR", "mcp")):
        server.add_tool(fn)
    return server


def main() -> None:
    build_server().run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
