import socket
import ssl

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.qradar.options import Options
from app.vdi import check_https

pytestmark = pytest.mark.anyio


async def test_local_spa_and_api_precedence(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("APP", encoding="utf8")
    (tmp_path / "assets/test.js").write_text("asset", encoding="utf8")
    monkeypatch.setenv("QRM_STATIC_DIR", str(tmp_path))
    monkeypatch.setenv("QRM_SWAGGER_DIR", str(tmp_path))
    app = create_app(Settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        assert (await client.get("/responses?progress=test")).text == "APP"
        assert (await client.get("/assets/test.js")).text == "asset"
        assert (await client.get("/api/v1/nonexistent")).status_code == 404
        assert (await client.get("/.env")).status_code == 404
        assert (await client.get("/api/v1/health")).json() == {"status":"ok"}
        docs = (await client.get("/docs")).text
        assert "/swagger/swagger-ui-bundle.js" in docs and "cdn.jsdelivr" not in docs


async def test_manual_tcp_only_and_ssl_validation(monkeypatch):
    calls = []
    def refused(endpoint, timeout):
        calls.append(endpoint)
        raise ConnectionRefusedError
    monkeypatch.setattr(socket, "create_connection", refused)
    check_https("example.invalid:444", Options())
    assert calls == []
    assert "TCP 연결 실패" in check_https("example.invalid", Options())["TCP 443"]
    assert calls == [("example.invalid", 443)]

    def cert_error(self, *a, **kw):
        assert self.verify_mode == ssl.CERT_REQUIRED
        raise ssl.SSLCertVerificationError
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: socket.socket())
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", cert_error)
    result = check_https("example.invalid", Options(verify_ssl=False))
    assert "SSL 인증서 오류" in result["HTTPS 인증서"]


async def test_empty_profile_rejects_mock_writes(api, application):
    application.state.empty_profile = True
    assert (await api.post("offenses/collect")).status_code == 409
    assert (await api.post("sync/sources")).status_code == 409
    assert (await api.post("integration/register", json={"mode":"mock","kind":"rules","ids":[1]})).status_code == 409
    assert (await api.get("offenses")).json() == []
