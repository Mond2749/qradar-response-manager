import asyncio

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app, create_app
from app.qradar import create_client
from app.qradar.live import LiveQRadarClient
from app.qradar.mock import MockQRadarClient


@pytest.fixture
def anyio_backend():
    return "asyncio"


def client(application=app):
    transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.anyio
async def test_health():
    async with client() as api:
        response = await api.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert isinstance(app.state.qradar, MockQRadarClient)


@pytest.mark.anyio
async def test_wrong_route_and_method():
    async with client() as api:
        assert (await api.get("/api/v2/health")).status_code == 404
        response = await api.post("/api/v1/health")
    assert response.status_code == 405
    assert "GET" in response.headers["allow"]
    assert response.json()["detail"]


@pytest.mark.anyio
async def test_internal_error_hides_details(caplog):
    test_app = create_app(Settings())

    @test_app.get("/failure")
    def fail():
        raise RuntimeError("demo-error-detail")

    async with client(test_app) as api:
        response = await api.get("/failure")
    assert response.status_code == 500
    assert "RuntimeError" in caplog.text
    assert "demo-error-detail" not in response.text + caplog.text


def test_env_override(monkeypatch):
    monkeypatch.setenv("BACKEND_PORT", "8020")
    assert Settings().backend_port == 8020
    monkeypatch.setenv("QRADAR_MODE", "live")
    with pytest.raises(ValidationError):
        Settings()


def test_no_live_fallback():
    mock = create_client("mock")
    assert asyncio.run(mock.list_events()).rows == ()
    assert asyncio.run(mock.query_logs(event_id="demo", aql="")).state == "complete"
    with pytest.raises(ValueError):
        create_client("live")
    from app.qradar.live import RemoteError
    with pytest.raises(RemoteError, match="연결 설정"):
        asyncio.run(LiveQRadarClient().list_events())
