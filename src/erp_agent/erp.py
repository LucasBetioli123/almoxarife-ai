"""Operações do ERP. As regras de negócio ficam aqui, não no prompt do agente:
mesmo que o modelo peça algo indevido, a operação é recusada."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AuditLog, Order, Product

VALID_STATUS = ("novo", "reservado", "faturado", "enviado", "cancelado")
NEXT_STATUS = {"reservado": "faturado", "faturado": "enviado"}


class ErpError(Exception):
    """Erro de regra de negócio, devolvido ao agente como mensagem legível."""


def _order(session: Session, order_id: int, lock: bool = False) -> Order:
    order = session.get(Order, order_id, with_for_update=lock or None)
    if order is None:
        raise ErpError(f"Pedido {order_id} não existe.")
    return order


def _lock_products(session: Session, order: Order) -> dict[str, Product]:
    """Trava os produtos do pedido sempre na mesma ordem, para dois pedidos não se travarem um ao outro."""
    return {sku: session.get(Product, sku, with_for_update=True) for sku in sorted({i.sku for i in order.items})}


def _order_dict(order: Order) -> dict:
    total = sum((i.unit_price * i.qty for i in order.items), Decimal("0"))
    return {
        "id": order.id,
        "status": order.status,
        "cliente": order.customer.name,
        "cidade": order.customer.city,
        "itens": [{"sku": i.sku, "qtd": i.qty, "preco_unit": float(i.unit_price)} for i in order.items],
        "total": float(total),
    }


def _audit(session: Session, actor: str, action: str, payload: dict) -> None:
    session.add(AuditLog(actor=actor, action=action, payload=payload))


def get_order(session: Session, order_id: int) -> dict:
    return _order_dict(_order(session, order_id))


def list_orders(session: Session, status: str | None = None, limit: int = 20) -> list[dict]:
    if status and status not in VALID_STATUS:
        raise ErpError(f"Status inválido: {status}. Use um de {', '.join(VALID_STATUS)}.")
    q = select(Order).order_by(Order.id).limit(min(limit, 100))
    if status:
        q = q.where(Order.status == status)
    return [_order_dict(o) for o in session.scalars(q)]


def check_stock(session: Session, sku: str) -> dict:
    p = session.get(Product, sku)
    if p is None:
        raise ErpError(f"Produto {sku} não existe.")
    return {"sku": p.sku, "nome": p.name, "estoque": p.stock}


def low_stock(session: Session, threshold: int = 2) -> list[dict]:
    q = select(Product).where(Product.stock <= threshold).order_by(Product.stock)
    return [{"sku": p.sku, "nome": p.name, "estoque": p.stock} for p in session.scalars(q)]


def reserve_order(session: Session, order_id: int, actor: str = "agent") -> dict:
    """Reserva o estoque de todos os itens. Tudo ou nada."""
    order = _order(session, order_id, lock=True)
    if order.status != "novo":
        raise ErpError(f"Pedido {order_id} está '{order.status}'; só pedidos 'novo' podem ser reservados.")
    products = _lock_products(session, order)
    missing = []
    for item in order.items:
        product = products[item.sku]
        if product.stock < item.qty:
            missing.append({"sku": item.sku, "pedido": item.qty, "disponivel": product.stock})
    if missing:
        session.rollback()
        raise ErpError(f"Estoque insuficiente para o pedido {order_id}: {missing}")
    for item in order.items:
        products[item.sku].stock -= item.qty
    order.status = "reservado"
    _audit(session, actor, "reserve_order", {"order_id": order_id})
    session.commit()
    return _order_dict(order)


def advance_order(session: Session, order_id: int, actor: str = "agent") -> dict:
    """Avança o pedido para a próxima etapa (reservado -> faturado -> enviado)."""
    order = _order(session, order_id, lock=True)
    nxt = NEXT_STATUS.get(order.status)
    if nxt is None:
        raise ErpError(f"Pedido {order_id} está '{order.status}' e não pode avançar.")
    order.status = nxt
    _audit(session, actor, "advance_order", {"order_id": order_id, "to": nxt})
    session.commit()
    return _order_dict(order)


def cancel_order(session: Session, order_id: int, reason: str, actor: str = "agent") -> dict:
    order = _order(session, order_id, lock=True)
    if order.status in ("enviado", "cancelado"):
        raise ErpError(f"Pedido {order_id} está '{order.status}' e não pode ser cancelado.")
    if not reason or len(reason.strip()) < 5:
        raise ErpError("Informe um motivo para o cancelamento.")
    if order.status in ("reservado", "faturado"):
        products = _lock_products(session, order)
        for item in order.items:  # devolve o estoque reservado
            products[item.sku].stock += item.qty
    order.status = "cancelado"
    _audit(session, actor, "cancel_order", {"order_id": order_id, "reason": reason.strip()})
    session.commit()
    return _order_dict(order)
