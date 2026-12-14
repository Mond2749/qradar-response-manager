from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import Session

from app.models import Offense, PROGRESS_STATES

pytestmark = pytest.mark.anyio


async def change(api, rows, progress, **values):
    targets = [{"id": row["id"], "version": row["progress_version"]} for row in rows]
    return await api.patch("subjects/progress", json=dict(targets=targets, progress=progress, **values))


async def cases(api, offense_id=7001):
    return (await api.get(f"offenses/{offense_id}")).json()["subjects"]


async def test_default_complete_reopen_and_history(api):
    await api.post("offenses/collect")
    row = (await cases(api))[2]
    assert row["status"] == "이메일 누락" and row["progress"] == "소명 대기"
    path = f'offenses/7001/subjects/{row["id"]}'
    result = await change(api, [row], "소명 완료", reason="검토 종료", review_comment="확인", response_text="가상 답변")
    assert result.json() == {"changed": 1}
    done = (await api.get(path)).json()
    assert done["completed_at"] and done["status"] == row["status"] and not done["eligible"]
    assert (await change(api, [done], "소명 완료")).json() == {"changed": 0}
    await change(api, [done], "소명 완료", review_comment="확인 보충")
    revised = (await api.get(path)).json()
    assert revised["completed_at"] == done["completed_at"]
    await change(api, [revised], "소명 진행 중", reason="재오픈")
    opened = (await api.get(path)).json()
    assert opened["completed_at"] is None and opened["response_text"] == "가상 답변"
    history = (await api.get(f'subjects/history?subject_id={row["id"]}')).json()
    assert len(history) == 3
    assert history[0]["previous"] == "소명 완료" and history[0]["current"] == "소명 진행 중"
    assert history[0]["actor"] == "로컬 담당자" and history[0]["reason"] == "재오픈"
    assert history[2]["changed_at"] and history[2]["review_comment"] == "확인"
    assert "response_text" not in (await api.get("subjects/history")).json()[0]
    await change(api, [opened], "소명 완료", reason="재완료")
    tracked = next(item for item in (await api.get("subjects")).json() if item["id"] == row["id"])
    assert tracked["first_completed_at"] and tracked["last_completed_at"] >= tracked["first_completed_at"]
    assert tracked["last_status_changed_at"] == tracked["last_completed_at"]
    assert len((await api.get(f'subjects/history?subject_id={row["id"]}')).json()) == 4
    filtered = await api.get("subjects/history?q=재완료&sort=offense_id&direction=asc")
    assert len(filtered.json()) == 1 and filtered.json()[0]["reason"] == "재완료"


async def test_atomic_batch_and_stale_edits(api):
    await api.post("offenses/collect")
    a, b, *_ = await cases(api)
    await change(api, [b], "회신 완료", response_text="B의 답변", review_comment="B 검토")
    assert (await change(api, [a, b], "소명 완료")).status_code == 409
    assert (await change(api, [a, {**b, "id": 999999}], "소명 완료")).status_code == 409
    assert (await change(api, [a, a], "소명 완료")).status_code == 422
    assert (await change(api, [a], "처리 불가")).status_code == 422
    assert (await change(api, [a], "검토 중", actor="임의 지정")).status_code == 422
    assert (await change(api, [a, b], "검토 중", response_text="공통 답변")).status_code == 422
    assert len((await api.get("subjects/history")).json()) == 1
    rows = await cases(api)
    assert (await change(api, rows[:2], "검토 중", reason="함께 확인")).json() == {"changed": 2}
    rows = await cases(api)
    assert [r["progress"] for r in rows] == ["검토 중", "검토 중", "소명 대기", "소명 대기"]
    for row, answer, review in [(a, "", ""), (b, "B의 답변", "B 검토")]:
        detail = (await api.get(f'offenses/7001/subjects/{row["id"]}')).json()
        assert (detail["response_text"], detail["review_comment"]) == (answer, review)


async def test_exclusion_stats_and_zero_denominator(api):
    stats = (await api.get("subjects/stats")).json()
    assert stats["completion_rate"] == 0 and set(stats["counts"]) == set(PROGRESS_STATES)
    await api.post("offenses/collect")
    rows = await cases(api)
    assert (await change(api, rows, "소명 제외", reason="   ")).status_code == 422
    await change(api, rows[:1], "소명 제외", reason="중복 확인")
    await change(api, rows[1:2], "소명 완료")
    stats = (await api.get("subjects/stats")).json()
    assert (stats["total"], stats["unfinished"], stats["completion_rate"]) == (4, 2, 33.3)
    assert stats["counts"]["소명 제외"] == 1
    assert len((await api.get("subjects?progress=미완료")).json()) == 2
    assert (await api.get("offenses/7001")).json()["status"] == "수집 완료"
    await change(api, await cases(api), "소명 제외", reason="전체 시험 제외")
    stats = (await api.get("subjects/stats")).json()
    assert stats["completion_rate"] == stats["unfinished"] == 0


async def test_independent_policy_progress_survives_collection_and_run(api):
    await api.post("offenses/collect?extended=true")
    first, second = await cases(api, 8006)
    assert first["user_id"] == second["user_id"] and first["policy_id"] != second["policy_id"]
    await change(api, [first], "재소명 요청", review_comment="추가 검토", reason="보완")
    await api.post("offenses/collect?extended=true")
    await api.post("offenses/8006/run")
    updated = (await api.get(f'offenses/8006/subjects/{first["id"]}')).json()
    assert updated["progress"] == "재소명 요청" and updated["review_comment"] == "추가 검토"
    assert (await cases(api, 8006))[1]["progress"] == "소명 대기"
    assert len((await api.get("subjects/history")).json()) == 1
    filters = dict(progress="재소명 요청", q="8006", policy_id=first["policy_id"], service_id=first["service_id"])
    assert [s["id"] for s in (await api.get("subjects", params=filters)).json()] == [first["id"]]
    filters.update(policy_id=second["policy_id"])
    assert (await api.get("subjects", params=filters)).json() == []


async def test_kst_filter_and_offense_block(api, engine):
    await api.post("offenses/collect")
    with Session(engine) as db, db.begin():
        db.get(Offense, 7001).detected_at = datetime(2026, 1, 1, 15, tzinfo=timezone.utc)
        from app.models import Subject
        subject = db.query(Subject).filter_by(offense_id=7001).first()
        assert subject.requested_at is None
        subject.requested_at = datetime(2026, 1, 1, 15, tzinfo=timezone.utc)
    assert len((await api.get("subjects?start=2026-01-02&end=2026-01-02&q=DEMO-A")).json()) == 1
    assert (await api.get("subjects?end=2026-01-01")).json() == []
    assert (await api.get("subjects?start=2026-01-02&end=2026-01-01")).status_code == 422
    requested = await api.get("subjects?date_by=requested_at&start=2026-01-02&end=2026-01-02")
    assert len(requested.json()) == 1
    assert (await api.get("subjects?date_by=invalid")).status_code == 422
    assert (await api.get("subjects?sort=invalid")).status_code == 422
    rows = await cases(api)
    await change(api, rows[:1], "소명 진행 중")
    await api.post("exceptions", json={"rule_id": 3101, "reason": "예외"})
    assert (await change(api, rows[1:], "소명 완료")).status_code == 409
    assert (await api.get("subjects/history")).json() == []
    assert (await api.get("subjects/stats")).json()["total"] == 0
