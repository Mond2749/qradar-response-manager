"""실제 송신 없이 Real 클라이언트와 로컬 설정 경계를 검증한다."""
import asyncio
import ssl

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aql import BY_USER, EVENTS, QueryError, render
from app.models import Execution, Offense, Subject
from app.qradar.live import LiveQRadarClient, RemoteError
from app.qradar.options import Options

pytestmark = pytest.mark.anyio
SECRET = "test-only-SEC-placeholder"
REAL = dict(mode="real", base_url="https://console.example.invalid", token=SECRET, version="34.5")
EVENT = dict(id=9234, rules=[{"id": 3101}], log_sources=[{"id": 1}], offense_source="private-demo",
             offense_type=10, start_time=1700000000000, description="hidden-demo")
PATH = "integration/"


async def configure(api, **changes):
    result = await api.put(PATH + "settings", json={**REAL, **changes})
    assert result.status_code == 200 and SECRET not in result.text
    return result.json()


async def check(api, kind, **params):
    result = await api.post(PATH + "probe", json={"kind": kind, "mode": "real", **params})
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert result.json()["trace_id"] == result.headers["x-request-id"]
    assert all(x not in result.text for x in (SECRET, "private-demo", "hidden-demo"))
    return result.json()


async def preview_ariel(api, **params):
    result = await api.post(PATH + "ariel/preview", json={"kind": "ariel", "mode": "real", **params})
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store", result.text
    return result.json()


async def test_settings_modes_ssl_and_secrets(api, application, caplog):
    initial = (await api.get(PATH + "settings")).json()
    assert initial["mode"] == "mock" and initial["verify_ssl"] and not initial["auto_collect"]
    assert Options().ssl_context().verify_mode == ssl.CERT_REQUIRED
    assert Options(verify_ssl=False).ssl_context() is False
    for bad in [{"base_url": "http://example.invalid"}, {"base_url": "https://a@b.invalid"},
                {"token": SECRET + "\r\n"}, {"ca_pem": "invalid"}, {"max_rows": 101}, {"max_minutes": 2881}]:
        response = await api.put(PATH + "settings", json={**REAL, **bad})
        assert response.status_code == 422 and SECRET not in response.text
    assert (await configure(api, version=""))["has_token"]
    assert SECRET not in (await api.get(PATH + "settings")).text
    assert not (await check(api, "rules"))["success"]
    assert (await api.post(PATH + "probe", json=dict(kind="auth", mode="mock"))).status_code == 409

    def version(req):
        assert req.url.path == "/api/help/versions" and req.headers["SEC"] == SECRET
        assert "Version" not in req.headers
        return httpx.Response(200, json=[{"version":"34.5"}, {"version":"1", "removed":True}])

    application.state.test_transport = httpx.MockTransport(version)
    assert (await check(api, "auth"))["versions"] == ["34.5"]
    patch = {k:v for k,v in REAL.items() if k != "token"}
    assert (await api.put(PATH + "settings", json=patch)).json()["has_token"]
    assert (await api.put(PATH + "settings", json={**patch, "base_url":"https://other.invalid"})).status_code == 422
    assert (await api.put(PATH + "settings", json={"mode":"mock"})).json() == initial
    assert (await check(api, "auth", mode="mock"))["versions"] == ["Mock"]
    assert SECRET not in caplog.text


@pytest.mark.parametrize("error,label", [
    (401,"인증 실패"), (403,"권한 부족"), (404,"경로"), (429,"한도"), (503,"서버 오류"),
    (302,"거부"), (httpx.ReadTimeout(SECRET),"시간 초과"), (httpx.ConnectError(SECRET),"연결 실패"),
    (httpx.ConnectError("CERTIFICATE_VERIFY_FAILED"),"인증서"),
])
async def test_remote_failure(api, application, error, label, caplog):
    def fail(req):
        if isinstance(error, Exception):
            raise error
        return httpx.Response(error, text=SECRET, headers={"Location":"https://other.invalid"})
    application.state.test_transport = httpx.MockTransport(fail)
    await configure(api)
    data = await check(api, "offenses")
    assert not data["success"] and label in data["error"]
    assert data["http_status"] == (error if isinstance(error, int) else None)
    assert SECRET not in caplog.text


async def test_offense_shape_no_write_or_fallback(api, application, engine):
    def handle(req):
        assert req.method == "GET" and req.headers["Version"] == "34.5" and req.headers["SEC"] == SECRET
        if req.url.path == "/api/siem/offenses":
            assert req.headers["Range"] == "items=0-4" and req.url.params["sort"] == "-start_time"
            return httpx.Response(200, json=[EVENT])
        return httpx.Response(200, json=EVENT)
    application.state.test_transport = httpx.MockTransport(handle)
    await configure(api)
    for params in [{}, {"offense_id":9234}]:
        result = await check(api, "offenses", **params)
        assert result["success"] and result["count"] == 1 and "description" in result["structure"]
        row = result["normalized"][0]
        assert row["offense_source"] == "***" and row["offense_type"] == 10
        assert row["start_time"].startswith("2023-11-14") and row["logsource_ids"] == [1] and row["rule_ids"] == [3101]
    assert not (await check(api,"offenses",offense_id=999))["success"]
    with Session(engine) as db:
        assert db.scalar(select(Offense)) is db.scalar(select(Subject)) is None
    assert (await api.post("offenses/collect")).status_code==409
    assert (await api.put("integration/settings",json={"mode":"mock"})).is_success
    assert (await api.post("offenses/collect")).json()["added"] == 5


@pytest.mark.parametrize("kind,path,key", [("rules","rules",3101),("sources","log-sources",1)])
async def test_selective_registration(api, application, kind, path, key):
    def handle(req):
        assert req.method == "GET" and req.headers["range"] == "items=5-14"
        assert req.url.params["fields"] == "id,name"
        assert req.url.path.endswith("/rules" if kind=="rules" else "/log_sources")
        return httpx.Response(200, json=[dict(id=key,name="다른 명칭"),dict(id=9111,name="가상"),dict(id=9112,name="생략")])
    application.state.test_transport = httpx.MockTransport(handle)
    await configure(api)
    before = (await api.get(path)).json()
    report = await check(api,kind,offset=5)
    assert [i["state"] for i in report["items"]] == ["변경","신규","신규"]
    assert report["items"][0]["mapped"] and before == (await api.get(path)).json()
    body = dict(mode="real", kind=kind, offset=5, ids=[key,9111])
    for count in (1,0):
        assert (await api.post(PATH+"register",json=body)).json()["added"] == count
    after = (await api.get(path)).json()
    assert all(r in after for r in before) and len(after)==len(before)+1
    assert any(r["id"]==9111 for r in after)


@pytest.mark.parametrize("case", ["offense","user","mixed","missing","timeout","error","excluded","limit","syntax","cleanup"])
async def test_policy_search(api, application, engine, case, caplog):
    await configure(api,search_timeout=1 if case=="timeout" else 10,max_rows=2,max_minutes=5 if case=="limit" else 60)
    policy = (await api.get("policies")).json()[0]
    pid = policy.pop("id")
    by_user = case in ("user","mixed")
    policy.update(field_mapping={"logsource_id":"source","custom":"attr"},
                  query_mode="user" if by_user else "offense", aql=BY_USER if by_user else EVENTS)
    if case == "syntax":
        policy["aql"] = EVENTS + "; DELETE"
    saved = await api.put(f"policies/{pid}",json=policy)
    if case=="syntax":
        assert saved.status_code==422
        assert (await api.get("policies")).json()[0]["aql"] != policy["aql"]
        # 이전 버전에서 잘못 저장된 쿼리도 실행 경계에서 차단해야 한다.
        from app.models import Extraction
        with Session(engine) as session, session.begin():
            session.get(Extraction,pid).aql=policy["aql"]
    else:
        assert saved.status_code==200
    if case == "excluded":
        assert (await api.post("exceptions",json=dict(rule_id=3101,reason="시험 제외"))).status_code == 201
    calls = []
    search_queries = []
    async def handle(req):
        path = req.url.path
        calls.append((req.method,path))
        if path == "/api/siem/offenses/9234":
            return httpx.Response(200,json=EVENT)
        if path == "/api/ariel/searches":
            assert req.method == "POST"
            query = req.url.params["query_expression"]
            search_queries.append(query)
            assert " LIMIT 3 START " in query and " STOP " in query
            assert ("'private-demo'" if by_user else "INOFFENSE(9234)") in query
            return httpx.Response(201,json={"search_id":"own-1"})
        if path.endswith("/results"):
            assert req.headers["range"] == "items=0-1"
            row = dict(source=1,user_id="private-demo",user_name="hidden-demo",attr="hidden-demo")
            if case == "missing":
                del row["user_name"]
            return httpx.Response(200,json={"events":[row, {**row,"user_id":"other"}] if case=="mixed" else [row]})
        assert path == "/api/ariel/searches/own-1"
        if req.method == "DELETE":
            return httpx.Response(403, text=SECRET) if case == "cleanup" else httpx.Response(202)
        if req.method == "POST":
            assert req.url.params["status"] == "CANCELED"
            return httpx.Response(200,json={})
        if case=="timeout":
            await asyncio.sleep(3)
        if case=="error":
            return httpx.Response(403,text=SECRET)
        return httpx.Response(200,json={"status":"WAIT" if case=="user" and len(calls)==3 else "COMPLETED","record_count":2 if case=="mixed" else 1})
    application.state.test_transport = httpx.MockTransport(handle)
    direct = await api.post(PATH + "probe", json=dict(
        mode="real", kind="ariel", offense_id=9234, policy_id=pid,
    ))
    assert direct.status_code == 409 and "미리보기" in direct.text and not calls
    preview_response = await api.post(PATH + "ariel/preview", json=dict(
        mode="real", kind="ariel", offense_id=9234, policy_id=pid,
        user_id="private-demo" if by_user else None,
    ))
    if case in ("excluded", "limit", "syntax"):
        assert preview_response.status_code == 422 and not any(path == "/api/ariel/searches" for _, path in calls)
        assert len(calls) == 1
        return
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview_response.headers["cache-control"] == "no-store"
    assert preview["max_rows"] == 2 and preview["timeout_seconds"] == min(
        1 if case == "timeout" else 15, 10)
    assert " LIMIT 3 START " in preview["query"] and "logsourceid IN (1)" in preview["query"]
    assert ("'private-demo'" if by_user else "INOFFENSE(9234)") in preview["query"]
    assert not any(path == "/api/ariel/searches" for _, path in calls)
    response = await api.post(PATH + "ariel/confirm", json={"preview_id": preview["preview_id"]})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert search_queries == [preview["query"]]
    assert response.json()["trace_id"] == response.headers["x-request-id"]
    data = response.json()
    calls_after_search = len(calls)
    repeated = await api.post(PATH + "ariel/confirm", json={"preview_id": preview["preview_id"]})
    assert repeated.status_code == 409 and len(calls) == calls_after_search
    assert data["success"] == (case in ("offense","user")), data
    from app import diagnostics as log
    rows = log.recent("aql")
    assert rows[0]["mixed"] == (case=="mixed")
    assert rows[0]["mapping_error"] == (case=="missing")
    assert rows[0]["timeout"] == (case=="timeout")
    if case=="cleanup":
        assert any(r["code"]=="CLEANUP" and r["state"]=="FAIL" for r in rows)
    if case=="timeout":
        assert any(r["code"]=="CANCEL" and r["state"]=="OK" for r in rows)
    files = "".join(p.read_text("utf8") for p in log.folder().glob("*.log"))
    assert all(value not in files for value in ("private-demo","hidden-demo",SECRET,"query_expression","own-1"))
    if data["success"]:
        assert data["subjects"] == 1 and all(m["present"]==1 for m in data["mapping"])
    assert calls[-1][0]=="DELETE"
    if case in ("timeout","error"):
        assert calls[-2][0]=="POST"
        assert "시간 초과" in data["error"] if case=="timeout" else data["http_status"]==403
    if case == "cleanup":
        assert "정리 실패" in data["error"] and "권한 부족" in data["error"] and data["http_status"] == 403
    if case=="missing":
        assert "user_id" in data["fields"] and "subjects" not in data and data["mapping"]
    if case=="mixed":
        assert "혼입" in data["error"]
    with Session(engine) as db:
        assert db.scalar(select(Execution)) is db.scalar(select(Subject)) is db.scalar(select(Offense)) is None
    assert "private-demo" not in caplog.text
    with pytest.raises(RemoteError):
        await LiveQRadarClient(Options(**REAL)).cleanup_search("someone-else")


async def test_ariel_preview_invalidated_by_policy_settings_and_expiry(api, application):
    await configure(api)
    calls = []

    def handle(req):
        calls.append((req.method, req.url.path))
        assert req.url.path == "/api/siem/offenses/9234"
        return httpx.Response(200, json=EVENT)

    application.state.test_transport = httpx.MockTransport(handle)

    async def preview():
        return await preview_ariel(api, policy_id=1, offense_id=9234)

    first = await preview()
    policy = (await api.get("policies")).json()[0]
    policy_id = policy.pop("id")
    policy["max_rows"] += 1
    assert (await api.put(f"policies/{policy_id}", json=policy)).status_code == 200
    changed_policy = await api.post(PATH + "ariel/confirm", json={"preview_id": first["preview_id"]})
    assert changed_policy.status_code == 409 and "정책 설정이 변경" in changed_policy.text

    second = await preview()
    assert (await configure(api))["mode"] == "real"
    changed_settings = await api.post(PATH + "ariel/confirm", json={"preview_id": second["preview_id"]})
    assert changed_settings.status_code == 409 and "연동 설정이 변경" in changed_settings.text

    third = await preview()
    application.state.aql_previews[third["preview_id"]]["expires_at"] = 0
    expired = await api.post(PATH + "ariel/confirm", json={"preview_id": third["preview_id"]})
    assert expired.status_code == 409 and "만료" in expired.text
    assert calls == [("GET", "/api/siem/offenses/9234")] * 3


async def test_ariel_offense_change_after_preview_blocks_search(api, application):
    await configure(api)
    calls = []

    def handle(req):
        calls.append((req.method, req.url.path))
        if req.url.path == "/api/siem/offenses/9234":
            changed = dict(EVENT)
            if len(calls) > 1:
                changed["description"] = "changed-demo"
            return httpx.Response(200, json=changed)
        pytest.fail(f"unexpected QRadar request: {req.method} {req.url.path}")

    application.state.test_transport = httpx.MockTransport(handle)
    preview = await preview_ariel(api, policy_id=1, offense_id=9234)
    response = await api.post(PATH + "ariel/confirm", json={"preview_id": preview["preview_id"]})
    assert response.status_code == 200 and not response.json()["success"]
    assert "미리보기 이후" in response.json()["error"]
    assert calls == [
        ("GET", "/api/siem/offenses/9234"),
        ("GET", "/api/siem/offenses/9234"),
    ]


async def test_new_synthetic_system(api):
    async def add(endpoint, **fields):
        response = await api.post(endpoint,json=fields)
        assert response.status_code==201, response.text
        return response.json()["id"]
    sid = await add("services",name="가상 은하")
    await add("log-sources",id=72002,name="은하 목록",service_id=sid,action="조회")
    await add("rules",id=72003,name="은하 확인")
    pid = await add("policies",service_id=sid,name="은하 정책",source_ids=[72002],rule_ids=[72003],aql=EVENTS)
    body = dict(source_id=72002,rule_id=72003,offense_id=72004)
    assert (await api.post("offenses/scenario",json=body)).json()["status"]=="수집 완료"
    assert (await api.post("offenses/scenario",json=body)).status_code==409
    await api.post("offenses/72004/run")
    result = (await api.get("offenses/72004")).json()
    assert result["policy_id"]==pid and len(result["subjects"])==1 and len(result["logs"])==2


async def test_single_real_search_and_ip_binding(application, api):
    await configure(api)
    application.state.test_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=EVENT)
    )
    preview = await preview_ariel(api, policy_id=1, offense_id=9234)
    with application.state.ariel_lock:
        response = await api.post(PATH + "ariel/confirm", json={"preview_id": preview["preview_id"]})
        assert response.status_code == 409 and "진행 중" in response.text
    policy = (await api.get("policies")).json()[0]
    policy["aql"] = EVENTS.replace(" START", " AND sourceip = '{{source_ip}}' START")
    event = dict(id=9234, start_time="2026-01-01T00:00:00+00:00", source_ip="192.0.2.1")
    assert "192.0.2.1" in render(policy, event, [1], "logs")[0]
    for invalid in ("invalid", "fe80::1%zone", "", 1):
        with pytest.raises(QueryError):
            render(policy, {**event, "source_ip": invalid}, [1], "logs")


async def test_preflight_is_limited_to_configured_real_qradar(application, api, monkeypatch):
    preflight = PATH + "preflight"
    unconfigured = await api.post(preflight, json={"address": "https://unapproved.example.invalid"})
    assert unconfigured.status_code == 409

    await configure(api)
    calls = []

    def check(address, options):
        calls.append((address, options.base_url))
        return {"TCP 443": "연결 성공", "HTTPS 인증서": "검증 성공"}

    monkeypatch.setattr("app.api.v1.integration.check_https", check)
    unapproved = await api.post(preflight, json={"address": "https://other.example.invalid"})
    assert unapproved.status_code == 409 and not calls

    approved = await api.post(preflight, json={"address": REAL["base_url"]})
    assert approved.status_code == 200 and approved.json()["HTTPS 인증서"] == "검증 성공"
    assert calls == [(REAL["base_url"], REAL["base_url"])]
