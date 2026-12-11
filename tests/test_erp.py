import pytest

from erp_agent import erp
from erp_agent.db import AuditLog, Product


def test_reserve_decrements_stock_and_audits(factory):
    with factory() as s:
        out = erp.reserve_order(s, 1001)
        assert out["status"] == "reservado"
        assert s.get(Product, "CAD-100").stock == 2
        assert s.get(Product, "AUT-050").stock == 9
        assert s.query(AuditLog).filter_by(action="reserve_order").count() == 1


def test_reserve_is_all_or_nothing(factory):
    with factory() as s:
        with pytest.raises(erp.ErpError, match="Estoque insuficiente"):
            erp.reserve_order(s, 1002)
    with factory() as s:
        assert s.get(Product, "RX-200").stock == 1
        assert erp.get_order(s, 1002)["status"] == "novo"


def test_cannot_cancel_shipped_order(factory):
    with factory() as s:
        with pytest.raises(erp.ErpError, match="não pode ser cancelado"):
            erp.cancel_order(s, 1004, "cliente desistiu")


def test_cancel_reserved_returns_stock(factory):
    with factory() as s:
        erp.cancel_order(s, 1003, "pedido duplicado")
        assert s.get(Product, "AUT-050").stock == 13


def test_cancel_requires_reason(factory):
    with factory() as s:
        with pytest.raises(erp.ErpError, match="motivo"):
            erp.cancel_order(s, 1001, "  ")


def test_advance_flow(factory):
    with factory() as s:
        assert erp.advance_order(s, 1003)["status"] == "faturado"
        assert erp.advance_order(s, 1003)["status"] == "enviado"
        with pytest.raises(erp.ErpError):
            erp.advance_order(s, 1003)


def test_list_and_low_stock(factory):
    with factory() as s:
        assert [o["id"] for o in erp.list_orders(s, "novo")] == [1001, 1002, 1005]
        assert {p["sku"] for p in erp.low_stock(s, 1)} == {"RX-200", "FOT-010"}
        with pytest.raises(erp.ErpError):
            erp.list_orders(s, "perdido")
