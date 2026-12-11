"""Modelo de dados do ERP simulado e das tarefas do agente (SQLAlchemy 2.x)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (JSON, ForeignKey, Integer, Numeric, String, Text, create_engine)
from sqlalchemy.orm import (DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(80))


class Product(Base):
    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    stock: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    # novo -> reservado -> faturado -> enviado ; qualquer um antes de "enviado" pode virar "cancelado"
    status: Mapped[str] = mapped_column(String(20), default="novo")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    customer: Mapped[Customer] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    order: Mapped[Order] = relationship(back_populates="items")


class AuditLog(Base):
    """Toda escrita feita no ERP fica registrada, com a origem (agente, tarefa)."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow)
    actor: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)


class AgentTask(Base):
    """Fila de tarefas do agente, guardada no próprio PostgreSQL."""
    __tablename__ = "agent_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    instruction: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|running|done|failed
    dry_run: Mapped[bool] = mapped_column(default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_calls: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)


def database_url() -> str:
    return os.getenv("DATABASE_URL", "sqlite:///./erp.db")


def make_engine(url: str | None = None):
    url = url or database_url()
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    return create_engine(url, **kwargs)


def make_session_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def init_db(engine) -> None:
    Base.metadata.create_all(engine)


def seed(session: Session) -> None:
    """Dados de exemplo: alguns pedidos têm estoque suficiente, outros não."""
    if session.query(Product).count():
        return
    session.add_all([
        Customer(id=1, name="Clínica Sorriso Ltda", city="Ribeirão Preto"),
        Customer(id=2, name="Hospital Santa Luzia", city="Campinas"),
        Customer(id=3, name="Odonto Center", city="São Paulo"),
        Product(sku="CAD-100", name="Cadeira odontológica", stock=4, price=Decimal("18900.00")),
        Product(sku="RX-200", name="Raio-X intraoral", stock=1, price=Decimal("12500.00")),
        Product(sku="AUT-050", name="Autoclave 21L", stock=10, price=Decimal("4300.00")),
        Product(sku="FOT-010", name="Fotopolimerizador", stock=0, price=Decimal("890.00")),
    ])
    session.flush()
    orders = [
        (1001, 1, "novo", [("CAD-100", 2), ("AUT-050", 1)]),
        (1002, 2, "novo", [("RX-200", 2)]),          # falta estoque de RX-200
        (1003, 3, "reservado", [("AUT-050", 3)]),
        (1004, 1, "enviado", [("CAD-100", 1)]),
        (1005, 3, "novo", [("FOT-010", 5)]),          # produto sem estoque
    ]
    prices = {p.sku: p.price for p in session.query(Product)}
    for oid, cid, status, items in orders:
        o = Order(id=oid, customer_id=cid, status=status)
        o.items = [OrderItem(sku=s, qty=q, unit_price=prices[s]) for s, q in items]
        session.add(o)
    session.commit()
