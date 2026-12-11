import pytest

from erp_agent.db import init_db, make_engine, make_session_factory, seed


@pytest.fixture
def factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'erp.db'}")
    init_db(engine)
    sf = make_session_factory(engine)
    with sf() as s:
        seed(s)
    return sf
