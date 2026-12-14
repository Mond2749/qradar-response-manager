"""브라우저 쓰기 테스트 전용 격리 서버. PostgreSQL에는 연결하지 않는다."""
import httpx
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from tempfile import TemporaryDirectory
from pathlib import Path

from app.core.config import Settings
from app.main import create_app
from app.models import Base
from app.seed import seed

app = create_app(Settings(qradar_mode="mock", qradar_console_url="", qradar_sec_token="",
                          qradar_version="", qradar_ca_file=""))


def simulated_console(req):
    if req.method == "GET" and req.url.path == "/api/help/versions":
        return httpx.Response(200, json=[{"version": "34.5"}])
    if req.method == "GET" and req.url.path == "/api/analytics/rules":
        return httpx.Response(200, json=[{"id": 9901, "name": "가상 시험 룰"}])
    return httpx.Response(403, text="test-only-response")


app.state.fixture = True
app.state.test_transport = httpx.MockTransport(simulated_console)
tempdir = TemporaryDirectory()
engine = create_engine("sqlite:///" + (Path(tempdir.name) / "demo.sqlite").as_posix())


@event.listens_for(engine, "connect")
def foreign_keys(connection, _):
    connection.execute("PRAGMA foreign_keys=ON")


Base.metadata.create_all(engine)
with Session(engine) as db, db.begin():
    seed(db)
app.state.engine = engine
