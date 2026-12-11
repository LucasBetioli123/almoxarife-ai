"""Testes contra PostgreSQL de verdade. Rodam só com TEST_DATABASE_URL definido, por exemplo:

    docker compose up -d db
    TEST_DATABASE_URL=postgresql+psycopg://erp:erp@localhost:5432/erp pytest tests/test_postgres.py
"""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from erp_agent.db import Base, init_db, make_engine, make_session_factory, seed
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
