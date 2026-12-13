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
    changed = await api.patch("subjects/progress", json={
        "targets": [{"id": subject["id"], "version": subject["progress_version"]}],
        "progress": "소명 진행 중",
        "reason": "합성 시험",
        "review_comment": "기존 의견 유지 확인",
    })
    assert changed.json()["changed"] == 1

    second = await confirm(api, await preview(api, 7001), 7001)
    assert second["counts"]["duplicate"] == 1 and second["counts"]["success"] == 0
    updated = (await api.get(f'offenses/7001/subjects/{subject["id"]}')).json()
    assert updated["progress"] == "소명 진행 중"
    assert updated["review_comment"] == "기존 의견 유지 확인"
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


async def test_real_manual_pipeline_uses_mock_http_and_existing_field_mapping(api, application):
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
            return httpx.Response(200, json={"status": "COMPLETED"})
        if request.url.path.endswith("/results"):
            return httpx.Response(200, json={"events": [{
                "offense_id": 9234, "rule_id": 3101, "source": 1,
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
            return httpx.Response(200, json={"status": "COMPLETED"})
        if request.url.path.endswith("/results"):
            return httpx.Response(200, json={"events": [{
                "offense_id": 9235, "rule_id": 3101, "logsourceid": 1,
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
