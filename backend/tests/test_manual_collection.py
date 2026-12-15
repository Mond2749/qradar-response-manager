from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aql import BY_USER
from app.models import CollectionRun, LogRow, Offense, ProgressHistory, Subject

pytestmark = pytest.mark.anyio
SECRET = "manual-test-SEC-placeholder"


def scope(offense_id=None):
    now = datetime.now(timezone.utc)
    return {
        "start": (now - timedelta(days=2)).isoformat(),
        "end": (now + timedelta(minutes=2)).isoformat(),
        **({"offense_id": offense_id} if offense_id is not None else {}),
    }


async def preview(api, offense_id):
    response = await api.post("collection/preview", json=scope(offense_id))
    assert response.status_code == 200, response.text
    return response.json()


async def confirm(api, report, offense_id):
    response = await api.post("collection/runs", json={
        "preview_id": report["preview_id"],
        "offense_ids": [offense_id],
        "confirmed": True,
    })
    assert response.status_code == 202, response.text
    return (await api.get(f'collection/runs/{response.json()["id"]}')).json()


async def test_manual_mock_preview_confirmation_and_duplicate_preservation(api, engine):
    assert (await api.get("collection/status")).json()["mode"] == "mock"
    first_preview = await preview(api, 7001)
    offense = first_preview["offenses"][0]
    assert offense["classification"] == "분류 완료"
    assert not {"offense_source", "source_ip", "description"} & offense.keys()
    assert "demo-a" not in repr(first_preview)

    invalid = await api.post("collection/runs", json={
        "preview_id": first_preview["preview_id"],
        "offense_ids": [7002],
        "confirmed": True,
    })
    assert invalid.status_code == 409

    first = await confirm(api, first_preview, 7001)
    assert first["status"] == "completed"
    assert first["counts"] == {"success": 1, "failed": 0, "duplicate": 0, "excluded": 0, "unclassified": 0}
    assert len((await api.get("offenses/7001")).json()["subjects"]) == 4
    subject = next(row for row in (await api.get("subjects")).json() if row["user_id"] == "demo-a")
    assert subject["managed"]
    changed = await api.patch("subjects/progress", json={
        "targets": [{"id": subject["id"], "version": subject["progress_version"]}],
        "progress": "소명 진행 중",
        "reason": "합성 시험",
        "review_comment": "기존 의견 유지 확인",
    })
    assert changed.status_code == 409
    assert (await api.post("reviews/decide", json={
        "targets": [{"id": subject["id"], "version": 0}],
        "action": "exclude", "reason": "기존 의견 유지 확인",
    })).is_success

    second = await confirm(api, await preview(api, 7001), 7001)
    assert second["counts"]["duplicate"] == 1 and second["counts"]["success"] == 0
    updated = (await api.get(f'offenses/7001/subjects/{subject["id"]}')).json()
    assert updated["managed"] and updated["progress"] == "소명 제외"
    assert updated["exclusion_reason"] == "기존 의견 유지 확인"
    assert len((await api.get(f'subjects/history?subject_id={subject["id"]}')).json()) == 1
    with Session(engine) as db:
        assert db.scalar(select(CollectionRun).where(CollectionRun.status == "completed"))
        assert db.scalar(select(LogRow).where(LogRow.offense_id == 7001))
    from app import diagnostics
    records = diagnostics.recent("collection")
    assert any(row["code"] == "COMPLETE" and row["trace"] == first["trace_id"] for row in records)
    assert "demo-a" not in repr(records) and SECRET not in repr(records)


async def test_default_offense_is_excluded_without_aql(api, engine):
    report = await preview(api, 8013)
    assert report["offenses"][0]["classification"] == "제외"
    run = await confirm(api, report, 8013)
    assert run["counts"]["excluded"] == 1
    assert run["counts"]["success"] == 0
    with Session(engine) as db:
        offense = db.get(Offense, 8013)
        assert offense.status == "제외"
        assert db.scalar(select(Subject).where(Subject.offense_id == 8013)) is None


async def test_preview_invalidated_when_policy_classification_changes(api, engine):
    report = await preview(api, 7001)
    assert (await api.post("exceptions", json={
        "rule_id": 3101, "reason": "합성 분류 변경",
    })).status_code == 201
    run = await confirm(api, report, 7001)
    assert run["counts"]["failed"] == 1
    assert "다시 미리보기" in run["items"][0]["reason"]
    with Session(engine) as db:
        assert db.get(Offense, 7001) is None


@pytest.mark.parametrize("missing",[False,True])
async def test_real_manual_pipeline_uses_mock_http_and_existing_field_mapping(api, application,missing):
    policy = (await api.get("policies")).json()[0]
    key = policy.pop("id")
    policy.update(
        identity_mode="field",
        offense_field="offense_source",
        query_mode="user",
        aql=BY_USER,
        field_mapping={"logsource_id": "source"},
    )
    assert (await api.put(f"policies/{key}", json=policy)).status_code == 200
    now = datetime.now(timezone.utc)
    event = {
        "id": 9234,
        "rules": [{"id": 3101, "name": "합성 룰", "source_id": 1}],
        "log_sources": [{"id": 1}],
        "offense_source": "demo-a",
        "offense_type": 10,
        "start_time": int(now.timestamp() * 1000),
        "description": "합성 Offense",
    }
    calls = []

    def handle(request):
        assert request.headers["SEC"] == SECRET
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/siem/offenses/9234":
            return httpx.Response(200, json=event)
        if request.url.path == "/api/ariel/searches":
            assert request.method == "POST"
            assert "demo-a" in request.url.params["query_expression"]
            return httpx.Response(201, json={"search_id": "manual-search"})
        if request.url.path == "/api/ariel/searches/manual-search" and request.method == "DELETE":
            return httpx.Response(202)
        if request.url.path == "/api/ariel/searches/manual-search":
            return httpx.Response(200, json={"status": "COMPLETED", "record_count":1})
        if request.url.path.endswith("/results"):
            return httpx.Response(200, json={"events": [{
                "offense_id": 9234, "devicetime": None if missing else event["start_time"]-1000, "rule_id": 3101, "source": 1,
                "user_id": "demo-a", "user_name": "가상대상 A", "marker": "A-01",
            }]})
        return httpx.Response(404)

    application.state.test_transport = httpx.MockTransport(handle)
    saved = await api.put("integration/settings", json={
        "mode": "real",
        "base_url": "https://console.example.invalid",
        "token": SECRET,
        "version": "34.5",
        "max_rows": 10,
    })
    assert saved.status_code == 200 and SECRET not in saved.text

    report = await preview(api, 9234)
    assert report["mode"] == "real"
    assert "demo-a" not in repr(report)
    run = await confirm(api, report, 9234)
    if missing:
        assert run["status"]=="partial" and "devicetime" in run["items"][0]["reason"]
        assert run["counts"]["success"]==0
        return
    assert run["mode"] == "real" and run["counts"]["success"] == 1, run["items"]
    assert run["counts"]["failed"] == 0
    assert ("POST", "/api/ariel/searches") in calls
    assert ("DELETE", "/api/ariel/searches/manual-search") in calls
    detail = (await api.get("offenses/9234")).json()
    assert detail["count"] == 1 and detail["subjects"][0]["user_id"] == "demo-a"
    assert detail["logs"][0]["logsourceid"] == 1


async def test_real_preview_authentication_failure_is_sanitized(api, application):
    application.state.test_transport = httpx.MockTransport(
        lambda request: httpx.Response(401, text=SECRET)
    )
    saved = await api.put("integration/settings", json={
        "mode": "real",
        "base_url": "https://console.example.invalid",
        "token": SECRET,
        "version": "34.5",
    })
    assert saved.status_code == 200
    response = await api.post("collection/preview", json=scope(9234))
    assert response.status_code == 502
    assert "인증 실패" in response.text
    assert SECRET not in response.text
    assert not (await api.get("collection/status")).json()["latest_run"]


async def test_real_auth_failure_is_recorded_and_safe_retry_succeeds(api, application):
    policy = (await api.get("policies")).json()[0]
    key = policy.pop("id")
    policy.update(
        identity_mode="field",
        offense_field="offense_source",
        query_mode="user",
        aql=BY_USER,
    )
    assert (await api.put(f"policies/{key}", json=policy)).status_code == 200
    event = {
        "id": 9235,
        "rules": [{"id": 3101, "source_id": 1}],
        "log_sources": [{"id": 1}],
        "offense_source": "demo-a",
        "offense_type": 10,
        "start_time": int(datetime.now(timezone.utc).timestamp() * 1000),
        "description": "합성 시험",
    }
    state = {"fail_search": True}

    def handle(request):
        if request.url.path == "/api/siem/offenses/9235":
            return httpx.Response(200, json=event)
        if request.url.path == "/api/ariel/searches" and state["fail_search"]:
            state["fail_search"] = False
            return httpx.Response(401, text=SECRET)
        if request.url.path == "/api/ariel/searches":
            return httpx.Response(201, json={"search_id": "retry-search"})
        if request.url.path == "/api/ariel/searches/retry-search" and request.method == "DELETE":
            return httpx.Response(202)
        if request.url.path == "/api/ariel/searches/retry-search":
            return httpx.Response(200, json={"status": "COMPLETED", "record_count":1})
        if request.url.path.endswith("/results"):
            return httpx.Response(200, json={"events": [{
                "offense_id": 9235, "devicetime": event["start_time"]-1000, "rule_id": 3101, "logsourceid": 1,
                "user_id": "demo-a", "user_name": "가상대상 A", "marker": "A-01",
            }]})
        return httpx.Response(404)

    application.state.test_transport = httpx.MockTransport(handle)
    saved = await api.put("integration/settings", json={
        "mode": "real",
        "base_url": "https://console.example.invalid",
        "token": SECRET,
        "version": "34.5",
    })
    assert saved.status_code == 200

    failed = await confirm(api, await preview(api, 9235), 9235)
    assert failed["status"] == "partial" and failed["counts"]["failed"] == 1
    assert "인증 실패" in failed["items"][0]["reason"]
    assert SECRET not in repr(failed)
    with Session(application.state.engine) as db:
        offense = db.get(Offense, 9235)
        assert offense.status == "조회 실패"
        assert db.scalar(select(Subject).where(Subject.offense_id == 9235)) is None

    retried = await confirm(api, await preview(api, 9235), 9235)
    assert retried["status"] == "completed" and retried["counts"]["success"] == 1
    assert (await api.get("offenses/9235")).json()["count"] == 1


async def test_log_retention_policy_has_no_implicit_expiry_or_deletion(api):
    initial = await api.get("collection/retention")
    assert initial.json() == {"retention_days": None, "automatic_deletion": False}
    saved = await api.put("collection/retention", json={"retention_days": 180})
    assert saved.json() == {"retention_days": 180, "automatic_deletion": False}
    assert (await api.get("collection/retention")).json()["retention_days"] == 180
    cleared = await api.put("collection/retention", json={"retention_days": None})
    assert cleared.json()["retention_days"] is None and not cleared.json()["automatic_deletion"]


async def test_resume_saved_raw_without_qradar_calls(api,application,engine,monkeypatch):
    from app import collection
    from app.api.v1 import operations
    from app.models import CollectionRunItem
    import asyncio
    validate=collection.validate_identity
    def fail(*args):
        raise collection.QueryError("식별 오류")
    monkeypatch.setattr(collection,"validate_identity",fail)
    run=await confirm(api,await preview(api,7001),7001)
    assert run["status"]=="partial"
    stages=run["items"][0]["stages"]
    assert stages["Raw AQL"]=="완료" and stages["대상자 분리"]=="실패"
    monkeypatch.setattr(collection,"validate_identity",validate)
    def blocked(*args):
        pytest.fail("불필요한 재조회")
    monkeypatch.setattr(collection,"fetch_raw",blocked)
    monkeypatch.setattr(application.state.qradar,"get_event",blocked)
    with Session(engine) as db,db.begin():
        job=db.get(CollectionRun,run["id"])
        job.status="running"
        job.counts={k:0 for k in job.counts}
        db.scalar(select(CollectionRunItem).filter_by(run_id=job.id)).status="pending"
    assert operations.recover(application)==[run["id"]]
    state=application.state
    await asyncio.to_thread(operations.c.execute_run,engine,state.collection_lock,state.ariel_lock,run["id"],
                            state.connection,state.test_transport,state.qradar)
    done=(await api.get("collection/runs/"+run["id"])).json()
    assert done["status"]=="completed" and done["items"][0]["stages"]["소명 생성"]=="완료"
    assert not operations.recover(application)


async def test_summary_retry_uses_only_saved_raw(api,application,monkeypatch):
    from app import summary,collection
    from app.aql import WINDOW
    cfg=(await api.get("policies")).json()[0]
    key=cfg.pop("id")
    cfg["summary_aql"]="SELECT user_id, COUNT(*) AS n FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id "+WINDOW
    assert (await api.put(f"policies/{key}",json=cfg)).is_success
    original=summary.split_summary
    async def partial(*a,**k):
        raise collection.QueryError("Summary 결과 미완료")
    monkeypatch.setattr(summary,"split_summary",partial)
    job=await confirm(api,await preview(api,7001),7001)
    assert job["status"]=="partial" and job["items"][0]["stages"]["Summary AQL"]=="실패"
    row=next(r for r in (await api.get("reviews")).json() if r["user_id"]=="demo-a")
    body={"action":"request","targets":[{"id":row["id"],"version":0}]}
    assert (await api.post("reviews/decide",json=body)).status_code==409
    monkeypatch.setattr(summary,"split_summary",original)
    def blocked(*args):
        pytest.fail("이미 수집한 원본을 다시 읽음")
    monkeypatch.setattr(collection,"fetch_raw",blocked)
    monkeypatch.setattr(application.state.qradar,"get_event",blocked)
    assert (await api.post("ops/run",json=[7001])).is_success
    assert (await api.get("ops")).json()["jobs"][0]["stages"]["Summary AQL"]=="완료"
    assert (await api.post("reviews/decide",json=body)).is_success


@pytest.mark.parametrize("fault", ["none", "description", "foreign", "partial", "short", "timeout", "ambiguous"])
async def test_api27_ariel_collection_contract(api, application, engine, fault):
    from app.aql import WINDOW

    policy = (await api.get("policies")).json()[0]
    key = policy.pop("id")
    if fault == "description":
        policy["description_keywords"] = ["합성"]
    policy.update(identity_mode="custom", query_mode="user", aql=BY_USER,
                  identity_aql="SELECT DISTINCT user_id FROM events WHERE INOFFENSE({{offense_id}}) " + WINDOW,
                  field_mapping={"event_time": "event_ms", "logsource_id": "source"},
                  summary_aql="SELECT user_id, MAX(event_ms) AS newest FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id " + WINDOW,
                  summary_fields=["user_id", "newest"])
    assert (await api.put(f"policies/{key}", json=policy)).is_success
    now = int(datetime.now(timezone.utc).timestamp()*1000)
    event = {"id": 9251, "rules": [{"id": 3101, "source_id": 1}], "description": "합성",
             "log_sources": [{"id": 1}], "start_time": now, "extra": {"preserve": True}}
    if fault == "description":
        del event["rules"]
    if fault == "ambiguous":
        event["rules"].append({"id":3101,"source_id":1})
    raw = {"user_id":"demo-a","user_name":"가상대상 A","source":"1","event_ms":now-2000,"marker":"ROW-1"}
    if fault == "foreign":
        raw["offense_id"] = 9252
    calls, removed, canceled = [], [], []
    states = iter(["WAIT", "EXECUTE", "SORTING"] if fault=="none" else [])

    def handle(request):
        assert request.headers["Version"] == "27.0" and request.headers["SEC"] == SECRET
        path = request.url.path
        if path == "/api/siem/offenses/9251":
            return httpx.Response(200, json=event)
        if path == "/api/ariel/searches":
            query = request.url.params["query_expression"]
            assert request.method == "POST" and "INOFFENSE(9251)" in query and "logsourceid IN (1)" in query
            calls.append(query)
            return httpx.Response(201, json={"search_id": f"search-{len(calls)}"})
        key = f"search-{len(calls)}"
        if path.endswith("/results"):
            assert request.headers["Range"] == "items=0-9"
            rows = [[{"user_id":"demo-a"}],[raw],[{"user_id":"demo-a","newest":now-2000}]][len(calls)-1]
            if fault=="partial" and len(calls)==2:
                return httpx.Response(206,headers={"Content-Range":"items 0-0/7"},json={"events":rows})
            return httpx.Response(200,json={"events":rows})
        assert path == "/api/ariel/searches/" + key
        if request.method=="DELETE":
            removed.append(key)
            return httpx.Response(202)
        if request.method=="POST":
            assert request.url.params["status"] == "CANCELED"
            canceled.append(key)
            return httpx.Response(202)
        return httpx.Response(200,json={"status":next(states,"TIMEOUT" if fault=="timeout" else "COMPLETED"),
                                        "record_count":2 if fault=="short" else 1})

    application.state.test_transport = httpx.MockTransport(handle)
    assert (await api.put("integration/settings",json={"mode":"real","base_url":"https://console.example.invalid",
                                                       "version":"27.0","token":SECRET,"max_rows":10})).is_success
    assert (await api.post("sync/sources")).status_code == 409
    report = await confirm(api, await preview(api,9251),9251)
    assert removed == [f"search-{i+1}" for i in range(len(calls))]
    assert canceled == (["search-1"] if fault=="timeout" else [])
    if fault=="none":
        simulated = await api.get("ops/simulation/9251")
        assert simulated.is_success and simulated.json()["previews"][0]["summary"][0]["newest"]==now-2000
    with Session(engine) as db:
        assert db.get(Offense,9251).raw_json == event
        if fault not in ("none","description"):
            assert report["status"]=="partial" and not db.scalar(select(Subject))
            assert not db.scalar(select(LogRow))
            return
        assert report["counts"]["success"] == 1 and len(calls)==3
        assert "demo-a" in calls[1] and "MAX(" in calls[2]
        subject = db.scalars(select(Subject)).one()
        assert subject.user_id=="demo-a" and subject.config["summary_result"]==[{"user_id":"demo-a","newest":now-2000}]
        row = db.scalars(select(LogRow)).one()
        scope = row.payload["_qrm_verified_scope"]
        assert scope["offense_id"] == 9251 and scope["logsourceid"] == 1 and scope["policy_id"] == subject.policy_id
        assert row.subject_id==subject.id and row.payload=={**raw,"_qrm_verified_scope":scope,"rule_id":None if fault=="description" else 3101,"offense_id":9251,"logsourceid":1}
