"""Operações expostas ao agente. As mesmas funções são publicadas pelo servidor MCP
e podem ser usadas direto como ferramentas LangChain (útil em testes)."""
from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from . import erp

READ_TOOLS = {"get_order", "list_orders", "check_stock", "low_stock"}
WRITE_TOOLS = {"reserve_order", "advance_order", "cancel_order"}


def make_operations(session_factory: sessionmaker[Session], actor: str = "agent") -> list[Callable]:
    """Cria as funções com sessão própria por chamada. Erros de regra viram {"erro": ...}."""

    def run(fn, *args, **kwargs):
        with session_factory() as s:
            try:
                return fn(s, *args, **kwargs)
            except erp.ErpError as exc:
                return {"erro": str(exc)}

    def get_order(order_id: int) -> dict:
        """Consulta um pedido: status, cliente, itens e valor total."""
        return run(erp.get_order, order_id)

    def list_orders(status: str | None = None, limit: int = 20) -> list[dict] | dict:
        """Lista pedidos, opcionalmente filtrando por status (novo, reservado, faturado, enviado, cancelado)."""
        return run(erp.list_orders, status, limit)

    def check_stock(sku: str) -> dict:
        """Consulta o estoque disponível de um produto pelo SKU."""
        return run(erp.check_stock, sku)

    def low_stock(threshold: int = 2) -> list[dict] | dict:
        """Lista produtos com estoque menor ou igual ao limite informado."""
        return run(erp.low_stock, threshold)

    def reserve_order(order_id: int) -> dict:
        """Reserva o estoque de todos os itens de um pedido 'novo' (tudo ou nada)."""
        return run(erp.reserve_order, order_id, actor=actor)

    def advance_order(order_id: int) -> dict:
        """Avança o pedido para a próxima etapa: reservado -> faturado -> enviado."""
        return run(erp.advance_order, order_id, actor=actor)

    def cancel_order(order_id: int, reason: str) -> dict:
        """Cancela um pedido que ainda não foi enviado, devolvendo o estoque reservado. Exige motivo."""
        return run(erp.cancel_order, order_id, reason, actor=actor)

    return [get_order, list_orders, check_stock, low_stock, reserve_order, advance_order, cancel_order]


def local_langchain_tools(session_factory: sessionmaker[Session], actor: str = "agent"):
    """As mesmas operações como ferramentas LangChain, sem passar pelo MCP."""
    from langchain_core.tools import StructuredTool

    return [StructuredTool.from_function(fn) for fn in make_operations(session_factory, actor)]
