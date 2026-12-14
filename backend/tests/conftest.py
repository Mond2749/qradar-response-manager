import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.main import create_app
from app.models import Base
from app.seed import seed


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        seed(db)
        seed(db)
    yield engine
    engine.dispose()


@pytest.fixture
def application(engine):
    app = create_app(Settings(qradar_mode="mock", qradar_console_url="", qradar_sec_token="",
                              qradar_ca_file="", qradar_version=""))
    app.state.engine = engine
    app.state.fixture = True
    app.state.test_transport = httpx.MockTransport(lambda _: pytest.fail("모의 응답이 필요합니다."))
    return app


@pytest.fixture
async def api(application):
    app = application
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/") as client:
        yield client


@pytest.fixture(autouse=True)
def isolated_logs(monkeypatch,tmp_path):
    monkeypatch.setenv("QRM_DATA",str(tmp_path))
