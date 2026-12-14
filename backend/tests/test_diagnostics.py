import json
import socket
import zipfile

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from app import __version__, diagnostics as log
from app.qradar.options import Options

pytestmark = pytest.mark.anyio


def local(application, host="127.0.0.1", peer="127.0.0.1"):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=application,client=(peer,80)),
                             base_url="http://"+host+"/api/v1/diagnostics/")


async def test_local_only_masked_log_and_bundle(application, tmp_path, monkeypatch):
    def unexpected(*args,**kw):
        pytest.fail("외부 연결 금지")
    monkeypatch.setattr(socket,"create_connection",unexpected)
    async with local(application,"other.invalid") as client:
        assert (await client.get("status")).status_code==403
    async with local(application,peer="192.0.2.5") as client:
        assert (await client.get("logs?file=error")).status_code==403
    secret = "test-only-private@example.invalid"
    log.event("backend","RUNTIME","ERROR",password=secret,endpoint=secret)
    row = log.recent("error")[0]
    with (log.folder()/"error.log").open("a",encoding="utf8") as fp:
        fp.write(secret+"\n"+json.dumps(dict(row,message=secret,extra=secret,stack=secret))+"\n")
    async with local(application) as client:
        status = await client.get("status")
        assert status.json()["checks"]["프로그램 버전"] == application.version
        assert status.json()["checks"]["TCP 443"]=="점검 전"
        assert status.headers["cache-control"]=="no-store"
        for file in ("../portable.json","backend.log","../error","config"):
            assert (await client.get("logs",params={"file":file})).status_code==422
        result = await client.get("logs?file=error&level=ERROR&q=runtime")
        assert len(result.json())==2 and secret not in result.text
        assert not (await client.get("logs?file=error&end=2000-01-01T00:00:00Z")).json()
        assert (await client.get("logs?file=error&start=2000-01-01")).status_code==422
        assert not (await client.get("logs?file=error&level=WARN")).json()
    with zipfile.ZipFile(log.bundle({"프로세스":"중지"},tmp_path)) as archive:
        assert set(archive.namelist())=={"diagnosis.json","errors.log"}
        assert json.loads(archive.read("diagnosis.json"))["version"] == application.version == __version__
        body = "".join(archive.read(n).decode() for n in archive.namelist())
        assert secret not in body and "RUNTIME" in body and str(tmp_path) not in body


@pytest.mark.parametrize("case,expected",[(401,"AUTH"),(403,"DENIED"),(404,"NOT_FOUND"),(406,"VERSION"),
    (429,"THROTTLE"),(503,"REMOTE"),(200,"JSON"),(httpx.ConnectError("getaddrinfo failed"),"DNS"),
    (httpx.ConnectError("host unreachable"),"ROUTE"),(httpx.ConnectTimeout("timeout"),"CONNECT_TIMEOUT"),
    (httpx.ConnectError("CERTIFICATE_VERIFY_FAILED"),"CERT"),(httpx.ConnectError("refused"),"TCP")])
async def test_qradar_codes_no_secret(api,application,case,expected):
    secret = "fake-testing-only-token"
    application.state.connection = Options(mode="real",base_url="https://example.invalid",token=secret,version="21.1")
    def reply(_):
        if isinstance(case,Exception):
            raise case
        return httpx.Response(case,text=secret)
    application.state.test_transport = httpx.MockTransport(reply)
    response = await api.post("integration/probe",json={"mode":"real","kind":"offenses","offense_id":9087432})
    assert not response.json()["success"]
    row = log.recent("qradar_api")[0]
    assert row["code"]==expected and row["trace"]==response.headers["x-request-id"]
    assert row["version"]=="21.1" and row["method"]=="GET" and row["elapsed_ms"]>=0
    assert row["endpoint"]=="/api/siem/offenses/{id}"
    files = "".join(p.read_text("utf8") for p in log.folder().glob("*.log"))
    assert secret not in files and "example.invalid" not in files and "9087432" not in files


async def test_postgres_down_status(application,monkeypatch):
    def fail():
        raise OperationalError("hidden-sql",None,Exception("hidden-password"))
    monkeypatch.setattr(application.state.engine,"connect",fail)
    async with local(application) as client:
        status = (await client.get("status")).json()
        assert "실패" in status["checks"]["PostgreSQL"]
        assert log.recent("error")[0]["code"]=="DB_ERROR"
        assert "hidden" not in (log.folder()/"postgresql.log").read_text("utf8")


async def test_rotation_and_debug(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL","DEBUG")
    monkeypatch.setenv("QRM_LOG_MB","1")
    monkeypatch.setenv("QRM_LOG_BACKUPS","2")
    log.initialize()
    path = log.folder()/"backend.log"
    for _ in range(3):
        with path.open("ab") as stream:
            stream.write(b" " * 1048576)
        log.event("backend","HTTP","DEBUG")
    assert path.stat().st_size<1048576 and len(list(log.folder().glob("backend.log.*")))==2
    try:
        raise RuntimeError("sensitive-stack-value")
    except RuntimeError as exc:
        log.event("backend","RUNTIME","ERROR",exc=exc)
    assert "test_diagnostics.py:" in log.recent("backend")[0]["stack"]
    assert "sensitive-stack-value" not in path.read_text("utf8")
    log.initialize()
    assert log.recent("backend")[0]["code"]=="RUNTIME"


async def test_mock_ariel_trace(api):
    preview = await api.post("integration/ariel/preview",json={
        "mode":"mock","kind":"ariel","offense_id":7001,"policy_id":1,
    })
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert "LIMIT" in preview.json()["query"] and "START " in preview.json()["query"]
    assert not log.recent("aql")
    response = await api.post("integration/ariel/confirm",json={"preview_id":preview.json()["preview_id"]})
    assert response.json()["success"]
    rows = log.recent("aql")
    assert {row["trace"] for row in rows}=={response.headers["x-request-id"]}
    assert len({row["search_trace"] for row in rows})==1
    assert rows[0]["count"]==5 and rows[0]["ariel_id"] and rows[0]["masked"]
    assert "CLEANUP" in {row["code"] for row in rows}
    assert "SELECT" not in (log.folder()/"aql.log").read_text("utf8")
