"""Testes contra PostgreSQL de verdade. Rodam só com TEST_DATABASE_URL definido, por exemplo:

    docker compose up -d db
    TEST_DATABASE_URL=postgresql+psycopg://erp:erp@localhost:5432/erp pytest tests/test_postgres.py
"""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from erp_agent import erp
from erp_agent.db import Base, Order, OrderItem, init_db, make_engine, make_session_factory, seed
from erp_agent.task_queue import TaskQueue

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL não definido")


@pytest.fixture
def pg_factory():
    engine = make_engine(URL)
    Base.metadata.drop_all(engine)
    init_db(engine)
    sf = make_session_factory(engine)
    with sf() as s:
        seed(s)
    yield sf
    engine.dispose()


def test_concurrent_workers_never_claim_same_task(pg_factory):
    queue = TaskQueue(pg_factory)
    ids = {queue.enqueue(f"tarefa {i}") for i in range(40)}
    with ThreadPoolExecutor(max_workers=8) as pool:
        claimed = list(pool.map(lambda _: queue.claim(), range(60)))
    got = [t.id for t in claimed if t is not None]
    assert len(got) == len(set(got)) == 40
    assert set(got) == ids


def test_same_order_is_never_reserved_or_cancelled_twice(pg_factory):
    """Dois workers no mesmo pedido: só um altera o estoque (AUT-050 começa com 10; o pedido leva 1)."""
    def attempt(operation, *args):
        with pg_factory() as s:
            try:
                operation(s, 1001, *args)
                return True
            except erp.ErpError:
                return False

    def stock():
        with pg_factory() as s:
            return erp.check_stock(s, "AUT-050")["estoque"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        reserved = list(pool.map(lambda _: attempt(erp.reserve_order), range(8)))
        assert (reserved.count(True), stock()) == (1, 9)
        cancelled = list(pool.map(lambda _: attempt(erp.cancel_order, "cliente desistiu"), range(8)))
        assert (cancelled.count(True), stock()) == (1, 10)


def test_cancelling_different_orders_returns_all_the_stock(pg_factory):
    """Pedidos diferentes com o mesmo produto, cancelados juntos: nenhuma devolução se perde."""
    with pg_factory() as s:
        s.add_all(Order(id=i, customer_id=1, status="reservado",
                        items=[OrderItem(sku="AUT-050", qty=1, unit_price=1)]) for i in range(2001, 2021))
        s.commit()

    def cancel(order_id):
        with pg_factory() as s:
            erp.cancel_order(s, order_id, "cliente desistiu")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(cancel, range(2001, 2021)))
    with pg_factory() as s:
        assert erp.check_stock(s, "AUT-050")["estoque"] == 30
