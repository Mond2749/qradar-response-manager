from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy.orm import Session

from app.aql import EVENTS, WINDOW
from app.models import Offense
from test_manual_collection import confirm, preview, scope

pytestmark = pytest.mark.anyio


async def policy(api, name, words, **options):
    response = await api.post("policies", json={
        "service_id": 1, "name": name, "description_keywords": words, "aql": EVENTS, **options,
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_three_policies_and_conflicts(api, application):
    await policy(api, "고객조회 과다", ["고객조회", "과다"], keyword_logic="AND", exclude_keywords=["예외"])
    await policy(api, "고객 다운로드 과다", ["고객 다운로드 과다", "다운로드 초과"], keyword_mode="exact")
    await policy(api, "비업시간 고객조회", ["비업시간", "야간"])

    async def match(text, ids=(1, 2)):
        return (await api.post("offenses/mapping-test", json={"source_ids": ids, "description": text})).json()

    for key, name in enumerate(["고객조회 과다", "고객 다운로드 과다", "비업시간 고객조회"], 9101):
        assert await match(name) == {"status": "분류 완료", "service": "가상포털", "policy": name, "reason": ""}
        application.state.qradar.scenario = {
            "id": key, "description": name, "start_time": datetime.now(timezone.utc).isoformat(),
            "log_sources": [{"id": 1}, {"id": 2}], "rules": [{"id": 9191, "source_id": 1}], "action": "가상",
        }
        report = await preview(api, key)
        assert report["offenses"][0]["mapping"] == f"가상포털 / {name}"
        assert (await confirm(api, report, key))["counts"]["success"] == 1
        detail = (await api.get(f"offenses/{key}")).json()
        assert detail["policy"] == name and detail["count"] == 1
    assert (await match("다운로드 초과"))["policy"] == "고객 다운로드 과다"
    assert (await match("야간 조회"))["policy"] == "비업시간 고객조회"
    for text in ["고객 다운로드 과다 발생", "고객조회", "예외 고객조회 과다"]:
        assert (await match(text))["status"] == "미분류"
    assert "정책 매핑 충돌" in (await match("야간 고객조회 과다"))["reason"]
    assert "시스템 매핑 충돌" in (await match("야간", [1, 3]))["reason"]
    assert (await match("야간", [1, 8888]))["status"] == "미분류"


async def test_paged_search_raw_preservation_manual_and_history(api, application, engine):
    await policy(api, "문서 내보내기", ["내보내기"])
    pid = await policy(api, "추가 검토", ["접근"])
    page = (await api.post("collection/preview", json={**scope(), "offset": 1, "limit": 2,
            "source_id": 1, "offense_source": "DEMO", "offense_type": "mock_user",
            "description": "접근", "qradar_status": "open"})).json()
    assert [r["id"] for r in page["offenses"]] == [7002]
    assert "추가 검토" in page["offenses"][0]["mapping"]
    assert (await api.get("offenses/7002")).status_code == 404
    run = await confirm(api, page, 7002)
    assert run["counts"]["success"] == 1
    assert (await api.post("collection/runs", json={
        "confirmed": True, "offense_ids": [7002], "preview_id": page["preview_id"]
    })).status_code == 409
    assert (await api.get("collection/runs")).json()[0]["trace_id"] == run["trace_id"]
    with Session(engine) as db:
        row = db.get(Offense, 7002)
        assert row.raw_json == await application.state.qradar.get_event(7002)
        assert row.logsource_ids == [1] and row.first_persisted_time > row.detected_at
    saved = (await api.get("offenses?page=1&description=접근&offense_type=mock_user&offense_source=demo&qradar_status=OPEN")).json()
    assert saved["total"] == 1 and saved["rows"][0]["policy_id"] == pid
    person = (await api.get("subjects")).json()[0]["id"]
    url = "offenses/7002/classification"
    data = {"policy_id": 1, "reason": "가상 변경", "confirmed": True}
    assert (await api.post(url, json={**data, "confirmed": False})).status_code == 409
    assert (await api.post(url, json=data)).status_code == 200
    assert (await api.get("subjects")).json() == []
    await confirm(api, await preview(api, 7002), 7002)
    detail = (await api.get("offenses/7002")).json()
    assert detail["policy_id"] == 1 and not detail["subjects"]
    assert any("가상 변경" in h["reason"] for h in detail["history"])
    await api.post(url, json={**data, "policy_id": None})
    await confirm(api, await preview(api, 7002), 7002)
    assert (await api.get("subjects")).json()[0]["id"] == person


async def test_unknown_fields_and_missing_sources(api, application):
    await policy(api, "가상 조회", ["과다"])
    raw = {"id": 8181, "start_time": int(datetime.now(timezone.utc).timestamp()*1000),
           "description": "조회 과다", "extra": {"nested": [1, None]}, "offense_type": 0}
    application.state.qradar.scenario = raw
    for sources in [None, [], [{"id": 1}, {}], [{"id": 1}, {"id": 3}], [999999]]:
        raw["log_sources"] = sources
        result = await confirm(api, await preview(api, 8181), 8181)
        assert result["counts"]["unclassified"] == 1
        detail = (await api.get("offenses/8181")).json()
        assert detail["raw_json"] == raw and not detail["subjects"]
    raw["log_sources"] = [{"id": "1"}, 2]
    run = await confirm(api, await preview(api, 8181), 8181)
    assert run["status"] == "partial" and run["counts"]["failed"] == 1
    assert run["items"][0]["stages"]["Raw AQL"] == "보류"
    detail = (await api.get("offenses/8181")).json()
    assert detail["source_ids"] == [1, 2] and detail["policy"] == "가상 조회"
    assert detail["status"] == "분류 완료"
    del raw["start_time"]
    assert (await api.post("collection/preview", json=scope(8181))).status_code == 502


async def test_policy_edit_invalidates_approval_and_no_rule_fallback(api):
    pid = await policy(api, "가상 정책", ["내보내기"])
    report = await preview(api, 7001)
    payload = {"service_id": 1, "name": "가상 정책", "description_keywords": ["문서"], "aql": EVENTS}
    await api.put(f"policies/{pid}", json=payload)
    assert (await confirm(api, report, 7001))["counts"]["failed"] == 1
    await api.put(f"policies/{pid}", json={**payload, "active": False})
    assert (await preview(api, 7001))["offenses"][0]["classification"] == "미분류"


async def test_batch_is_atomic(api):
    for key in (51, 52):
        assert (await api.post("log-sources", json={"id": key, "name": str(key), "action": "조회",
                                                   "source_type": "합성"})).status_code == 201
    path = "log-sources/mapping"
    assert (await api.post(path, json={"source_ids": [51, 52, 91], "service_id": 1})).status_code == 404
    assert all(r["service_id"] is None for r in (await api.get("log-sources")).json() if r["id"] in (51, 52))
    assert (await api.post(path, json={"source_ids": [51, 52], "service_id": 1})).json()["updated"] == 2
    assert (await api.post(path, json={"source_ids": [1, 52], "service_id": 2})).status_code == 409


async def test_real_version_and_range_http_only(api, application):
    def respond(request):
        assert request.headers["Version"] == "27.0" and request.headers["Range"] == "items=2-3"
        assert "fields" not in request.url.params and "start_time" in request.url.params["filter"]
        return httpx.Response(403, text="hidden-value")
    application.state.test_transport = httpx.MockTransport(respond)
    await api.put("integration/settings", json={"mode": "real", "base_url": "https://console.example.invalid",
                                               "token": "test-placeholder", "version": "27.0"})
    error = await api.post("collection/preview", json={**scope(), "limit": 2, "offset": 2})
    assert error.status_code == 502 and "hidden-value" not in error.text and "Trace ID" in error.text
    assert (await api.get("collection/status")).json()["mode"] == "real"


async def test_mock_summary_and_raw(api):
    summary = "SELECT user_id, COUNT(*) AS total FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id " + WINDOW
    config = {"name": "가상", "service_id": 1, "source_ids": [1], "summary_aql": summary,
              "summary_fields": ["user_id", "total"], "aql": EVENTS.replace("*", "user_id AS account")}
    body = {"policy": config, "offense_id": 7001, "stage": "summary"}
    report = (await api.post("aql/preview", json=body)).json()
    assert "GROUP BY user_id" in report["query"] and report["rows"] == []
    result = (await api.post("aql/test", json=body)).json()
    assert len(result["rows"]) == 4 and result["rows"][0] == {"user_id": "demo-a", "total": 2}
    raw = (await api.post("aql/test", json={**body, "stage": "logs"})).json()
    assert raw["rows"][0] == {"account": "demo-a"}
    config["summary_aql"] += "; DELETE"
    assert "error" in (await api.post("aql/test", json=body)).json()


async def test_mock_ariel_has_stable_time_across_clients(monkeypatch):
    from datetime import timedelta
    from app.qradar import create_client, mock

    first = await create_client("mock", demo=True).get_event(7001)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=5)

    monkeypatch.setattr(mock, "datetime", Later)
    assert await create_client("mock", demo=True).get_event(7001) == first
