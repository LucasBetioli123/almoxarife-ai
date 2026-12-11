"""Sobe o servidor MCP de verdade (stdio) e usa as ferramentas pelo protocolo."""
import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.mark.asyncio
async def test_mcp_server_lists_and_calls_tools(tmp_path):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "erp_agent.mcp_server"],
        env={**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path / 'mcp.db'}"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert {"get_order", "reserve_order", "cancel_order", "low_stock"} <= names
            result = await session.call_tool("check_stock", {"sku": "RX-200"})
            assert json.loads(result.content[0].text)["estoque"] == 1
