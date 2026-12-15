from io import BytesIO

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import LogRow, Subject

pytestmark = pytest.mark.anyio


async def test_collection_and_isolation(api):
    assert (await api.post("offenses/collect")).json()["added"] == 5
    assert (await api.post("offenses/collect")).json()["added"] == 0
    offenses = (await api.get("offenses")).json()
    assert [r["status"] for r in offenses] == ["수집 완료", "미매핑", "검토 필요", "조회 실패", "결과 없음"]
    assert len((await api.get("offenses?status=미매핑")).json()) == 1
    assert len((await api.get("offenses?service_id=1&policy_id=1")).json()) == 1
    assert (await api.get("offenses?start=2099-01-01")).json() == []
    detail = (await api.get("offenses/7001")).json()
    assert len(detail["logs"]) == 5 and detail["count"] == 4
    people = detail["subjects"]
    assert [p["count"] for p in people] == [2, 1, 1, 1]
    assert [p["email"] for p in people] == ["a@example.invalid", "b@example.invalid", None, None]
    assert [p["status"] for p in people] == ["정상", "정상", "이메일 누락", "후보 중복"]
    for person in people:
        key = person["id"]
        result = (await api.get(f"offenses/7001/subjects/{key}")).json()
        assert len(result["logs"]) == person["count"]
        assert all(log["user_id"] == person["user_id"] for log in result["logs"])
        assert (await api.get(f"offenses/7002/subjects/{key}")).status_code == 404


async def test_invalid_assignment_rejected(api, engine):
    await api.post("offenses/collect")
    with Session(engine) as db:
        log = db.scalar(select(LogRow).where(LogRow.user_id == "demo-a"))
        log.subject_id = db.scalar(select(Subject.id).where(Subject.user_id == "demo-b"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        log.payload = {**log.payload, "user_id": "demo-b"}
        key = log.subject_id
        db.commit()
    result = await api.get(f"offenses/7001/subjects/{key}")
    assert result.status_code == 409
    assert "demo-b" not in result.text


async def test_keyword_conflict_and_retry(api):
    rules = (await api.get("rules")).json()
    assert rules[1]["state"] == "미매핑"
    assert len(rules[2]["candidates"]) == 2
    await api.post("offenses/collect")
    assert (await api.get("offenses/7003")).json()["logs"] == []
    await api.put("rules/3103/mapping", json={"policy_id": 1})
    await api.post("offenses/collect")
    assert (await api.get("offenses/7003")).json()["count"] == 1
    assert len((await api.get("subjects")).json()) == 5
    assert (await api.delete("services/1")).status_code == 409
    assert (await api.delete("policies/1")).status_code == 409


async def test_catalog_and_manual_override(api):
    service = {"name": "가상 추가"}
    key = (await api.post("services", json=service)).json()["id"]
    assert (await api.post("services", json=service)).status_code == 409
    assert (await api.put(f"services/{key}", json={"name": "가상 수정"})).status_code == 200
    policy = {"service_id": key, "name": "가상 정책", "keywords": ["가상 조건"]}
    pid = (await api.post("policies", json=policy)).json()["id"]
    assert (await api.post("rules", json={"id": 9999, "name": "가상 조건 테스트"})).status_code == 201
    assert (await api.get("services")).json()[-1]["rules"] == 1
    assert (await api.put("rules/9999/mapping", json={"policy_id": 1})).status_code == 200
    await api.put(f"policies/{pid}", json={**policy, "active": False})
    assert (await api.get("rules")).json()[-1]["state"] == "직접 매핑"
    assert (await api.delete(f"policies/{pid}")).status_code == 200
    assert (await api.delete(f"services/{key}")).status_code == 200


@pytest.mark.parametrize("uid,expected", [("account", 4), ("unknown", 0), ("action", 0)])
async def test_policy_identity(api, uid, expected):
    policy = (await api.get("policies")).json()[0]
    key = policy.pop("id")
    policy.update(user_id_field=uid, user_name_field="display")
    assert (await api.put(f"policies/{key}", json=policy)).status_code == 200
    await api.post("offenses/collect")
    assert len((await api.get("subjects")).json()) == expected


def workbook(rows):
    book = Workbook()
    book.active.append(["이름", "계정", "메일"])
    for row in rows:
        book.active.append(row)
    stream = BytesIO()
    book.save(stream)
    return {"file": ("demo.xlsx", stream.getvalue())}


async def test_roster_preview_and_validation(api):
    await api.post("offenses/collect")
    files = workbook([
        ["가상대상 A", "other", "alias@example.invalid"],
        ["가상대상 B", "demo-b", "new@example.invalid"],
        ["가상대상 C", "demo-c", "new@example.invalid"],
        ["가상대상 D", "demo-d", "invalid"],
    ])
    preview = await api.post("employees/preview", files=files)
    assert preview.json()["columns"] == ["이름", "계정", "메일"]
    mapping = {"user_id": "계정", "user_name": "이름", "email": "메일"}
    response = await api.post("employees/import", files=files, data=mapping)
    assert response.json() == {"count": 4, "issues": 3}
    people = (await api.get("subjects")).json()
    assert [p["status"] for p in people] == ["미매핑", "이메일 중복", "이메일 중복", "이메일 오류"]
    assert all(not p["email"] for p in people)
    bad = await api.post("employees/import", files=files, data={**mapping, "user_id": "이름"})
    assert bad.status_code == 422
    assert (await api.post("employees/preview", files={"file": ("x.xlsx", b"invalid")})).status_code == 422
    assert len((await api.get("employees")).json()) == 4


async def test_ariel(api):
    assert (await api.get("mock/siem/offenses?simulate_error=true")).status_code == 503
    assert (await api.get("mock/siem/offenses/7001")).json()["rule_id"] == 3101
    assert (await api.get("mock/analytics/rules/3101")).json()["name"].startswith("DemoPortal")
    for offense in (7001, 7004, 7005):
        start = await api.post("mock/ariel/searches", json={"offense_id": offense})
        url = "mock/ariel/searches/" + start.json()["search_id"]
        assert (await api.get(url + "/results")).status_code == 409
        assert (await api.get(url)).json()["status"] == "RUNNING"
        state = (await api.get(url)).json()["status"]
        response = await api.get(url + "/results")
        if offense == 7004:
            assert state == "ERROR" and response.status_code == 502
        else:
            assert state == "COMPLETED"
            assert len(response.json()["events"]) == (5 if offense == 7001 else 0)


async def test_integrated_classification(api, engine):
    result = (await api.post("offenses/collect?extended=true")).json()
    assert result["added"] == 21
    assert (await api.post("offenses/collect?extended=true")).json()["added"] == 0
    rows = {o["id"]: o for o in (await api.get("offenses")).json()}
    assert not {8013, 8014}.intersection(rows)
    assert rows[8001]["service"] == "가상포털" and rows[8001]["action"] == "고객조회"
    assert rows[8002]["policy"] != rows[8001]["policy"]
    assert rows[8003]["action"] == "다운로드"
    assert rows[8004]["service"] == "가상모바일"
    assert rows[8005]["status"] == "수집 완료"
    assert rows[8007]["source_ids"] == [1, 5] and rows[8007]["count"] == 2
    assert rows[8008]["status"] == rows[8012]["status"] == rows[8016]["status"] == "미분류"
    assert rows[8009]["status"] == "검토 필요"
    assert rows[8010]["status"] == "시간 초과"
    assert rows[8011]["status"] == "검토 필요" and rows[8011]["count"] == 0
    assert "불일치" in rows[8011]["reason"]
    assert rows[8015]["count"] == 1
    detail = (await api.get("offenses/8006")).json()
    assert len(detail["subjects"]) == 2
    assert len({s["policy_id"] for s in detail["subjects"]}) == 2
    assert len({s["user_id"] for s in detail["subjects"]}) == 1
    for person in detail["subjects"]:
        result = (await api.get(f'offenses/8006/subjects/{person["id"]}')).json()
        assert len(result["logs"]) == 1 and result["eligible"]
    excluded = (await api.get("offenses?status=제외")).json()
    assert {o["id"] for o in excluded} == {8013, 8014}
    for key in (8013, 8014, 8016, 8008, 8009, 8012):
        item = (await api.get(f"offenses/{key}")).json()
        assert item["executions"] == item["subjects"] == item["logs"] == []
    assert (await api.post("offenses/8013/run")).status_code == 409
    assert {r["id"] for r in (await api.get("offenses?source_id=5&user_id=demo-a")).json()} == {8007}
    with Session(engine) as db:
        people = db.scalars(select(Subject)).all()
        assert len(people) == len({(p.offense_id, p.policy_id, p.user_id) for p in people})


async def test_exception_priority_and_lifecycle(api):
    assert (await api.post("exceptions", json={"reason": "빈 조건"})).status_code == 422
    await api.post("exceptions", json={"keyword": "과다 조회", "reason": "키워드"})
    exact = {"rule_id": 4101, "reason": "명시적 제외"}
    key = (await api.post("exceptions", json=exact)).json()["id"]
    await api.post("offenses/collect?extended=true")
    item = (await api.get("offenses/8001")).json()
    assert item["status"] == "제외" and "명시적 제외" in item["reason"]
    assert not item["executions"] and not item["subjects"]
    await api.put(f"exceptions/{key}", json={**exact, "active": False})
    assert "키워드" in (await api.get("offenses/8001")).json()["reason"]
    await api.delete("exceptions/1")
    await api.delete(f"exceptions/{key}")
    await api.post("offenses/collect?extended=true")
    item = (await api.get("offenses/8001")).json()
    assert item["count"] == 1 and any(h["status"] == "제외" for h in item["history"])
    person_id = item["subjects"][0]["id"]
    await api.post("exceptions", json={"rule_name": item["rule"], "source_id": 1, "reason": "로그소스 제외"})
    assert (await api.get(f"offenses/8001/subjects/{person_id}")).status_code == 409
    assert not (await api.get("offenses/8001")).json()["logs"]
    assert not (await api.get("offenses?offense_id=8001")).json()


async def test_mixed_default_does_not_suppress_business_rule(api):
    await api.post("exceptions", json={"keyword": "기본 Offense", "reason": "기본 룰"})
    await api.post("offenses/collect?extended=true")
    item = (await api.get("offenses/8015")).json()
    assert item["status"] == "수집 완료" and item["count"] == 1
    assert [r["rule_id"] for r in item["logs"]] == [4101]


async def test_aql_preview_limits_and_history(api):
    config = (await api.get("policies")).json()[0]
    key = config.pop("id")
    params = {"policy_id": key, "policy": config, "offense_id": 7001}
    result = (await api.post("aql/preview", json=params)).json()
    assert "INOFFENSE(7001)" in result["query"] and "{{" not in result["query"]
    assert not (await api.get("aql-history")).json()
    result = (await api.post("aql/test", json=params)).json()
    assert len(result["rows"]) == 5
    config["max_rows"] = 4
    assert "초과" in (await api.post("aql/test", json=params)).json()["error"]
    config["query_mode"] = "user"
    assert "error" in (await api.post("aql/test", json=params)).json()
    from app.aql import BY_USER, EVENTS
    config["aql"] = BY_USER
    for bad in (None, "", "bad'value", "a b"):
        assert "error" in (await api.post("aql/test", json={**params, "user_id": bad})).json()
    params["user_id"] = "demo-a"
    result = (await api.post("aql/test", json=params)).json()
    assert len(result["rows"]) == 2
    assert all(row["user_id"] == "demo-a" for row in result["rows"])
    config["query_mode"] = "offense"
    for bad in ("DELETE FROM events", EVENTS + ";", EVENTS.replace("offense_id", "bad"),
                EVENTS.replace("INOFFENSE", "NOT INOFFENSE"), EVENTS.replace("START", "OR 1=1 START")):
        config["aql"] = bad
        assert "error" in (await api.post("aql/test", json=params)).json()
    assert (await api.get("aql-history")).json()[0]["status"] != "완료"
    config["aql"] = EVENTS
    params.update(start="2026-12-01T00:00:00Z", end="2026-12-02T00:00:00Z")
    assert "error" in (await api.post("aql/preview", json=params)).json()
    assert (await api.post("aql/test", json={**params, "offense_id": 8013})).status_code == 409


async def test_source_edit_and_policy_mapping(api):
    assert len((await api.get("mock/log_sources")).json()) >= 5
    source = {"id": 50, "name": "가상 로그", "action": "조회", "service_id": 1}
    assert (await api.post("log-sources", json=source)).status_code == 201
    config = (await api.get("policies")).json()[0]
    key = config.pop("id")
    config.update(source_ids=[1, 50], rule_ids=[3101, 3102])
    assert (await api.put(f"policies/{key}", json=config)).status_code == 200
    assert (await api.put("log-sources/50", json={**source, "name": "변경"})).status_code == 200
    assert set((await api.get("policies")).json()[0]["source_ids"]) == {1, 50}
    assert (await api.put("log-sources/50", json={**source, "service_id": 2})).status_code == 409
    assert (await api.post("sync/rules")).json()["added"] == 1
    assert (await api.post("sync/rules")).json()["added"] == 0
