from datetime import datetime, timezone
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.templates import resolve_template
from app.models import LogRow, Subject

pytestmark = pytest.mark.anyio


async def configure_templates(api):
    policy = (await api.get("policies")).json()[0]
    scope = {"service_id": policy["service_id"], "policy_id": policy["id"]}
    payloads = {
        "mail": {
            "name": "합성 소명 메일",
            "subject_template": "[{{case_id}}] {{user_id}}",
            "body_template": "<p>{{user_name}} · {{summary}} · {{response_text}}</p>",
            "columns": [],
            **scope,
        },
        "summary": {
            "name": "합성 요약",
            "subject_template": "",
            "body_template": "{{user_id}} · {{count}} · {{log.marker}}",
            "columns": [],
            **scope,
        },
        "excel": {
            "name": "합성 상세",
            "subject_template": "",
            "body_template": "",
            "columns": [
                {"label": "Case ID", "variable": "case_id"},
                {"label": "표식", "variable": "log.marker"},
                {"label": "요약", "variable": "summary"},
            ],
            **scope,
        },
    }
    ids = {}
    for kind, body in payloads.items():
        response = await api.post(f"templates/{kind}", json=body)
        assert response.status_code == 201, response.text
        ids[kind] = response.json()["id"]
    return policy, payloads, ids


async def test_templates_version_mapping_and_safe_subject_materials(api, engine):
    await api.post("offenses/collect")
    policy, payloads, ids = await configure_templates(api)
    system_mail = {
        "name": "시스템 기본 메일", "service_id": policy["service_id"],
        "subject_template": "[{{case_id}}]", "body_template": "<p>{{user_name}}</p>",
    }
    common_mail = {
        "name": "공통 기본 메일", "subject_template": "[{{case_id}}]",
        "body_template": "<p>{{user_name}}</p>",
    }
    assert (await api.post("templates/mail", json=system_mail)).status_code == 201
    assert (await api.post("templates/mail", json=common_mail)).status_code == 201
    with Session(engine) as db:
        assert resolve_template(db, "mail", policy["service_id"], policy["id"]).name == "합성 소명 메일"
        assert resolve_template(db, "mail", policy["service_id"], 999999).name == "시스템 기본 메일"
        assert resolve_template(db, "mail", 999999, 999999).name == "공통 기본 메일"
    offense = (await api.get("offenses/7001")).json()
    subject_a = next(row for row in offense["subjects"] if row["user_id"] == "demo-a")
    subject_b = next(row for row in offense["subjects"] if row["user_id"] == "demo-b")

    updated = {**payloads["mail"], "body_template": "<p>{{case_id}} · {{user_name}} · {{summary}} · {{response_text}}</p>"}
    changed = await api.put(f'templates/mail/{ids["mail"]}', json=updated)
    assert changed.status_code == 200 and changed.json()["version"] == 2
    versions = (await api.get(f'templates/mail/{ids["mail"]}/versions')).json()
    assert [row["version"] for row in versions] == [2, 1]

    duplicate = await api.post(f'templates/mail/{ids["mail"]}/duplicate')
    assert duplicate.status_code == 201
    clone_id = duplicate.json()["id"]
    listed = (await api.get("templates/mail")).json()
    assert next(row for row in listed if row["id"] == clone_id)["active"] is False
    collision = await api.post("templates/mail", json=payloads["mail"])
    assert collision.status_code == 409

    invalid = await api.post("templates/mail", json={
        **payloads["mail"], "name": "잘못된 변수", "body_template": "<p>{{unknown}}</p>",
    })
    assert invalid.status_code == 422
    self_referencing_summary = await api.post("templates/summary", json={
        **payloads["summary"], "name": "자기 참조 요약", "body_template": "{{summary}}",
    })
    assert self_referencing_summary.status_code == 422
    unsafe_html = await api.post("templates/mail", json={
        **payloads["mail"], "name": "외부 연결 차단", "body_template": '<img src="https://example.invalid/x">',
    })
    assert unsafe_html.status_code == 422

    changed = await api.patch("subjects/progress", json={
        "targets": [{"id": subject_a["id"], "version": subject_a["progress_version"]}],
        "progress": subject_a["progress"],
        "response_text": '<img src=x onerror="alert(1)">',
    })
    assert changed.status_code == 200
    with Session(engine) as db, db.begin():
        row = db.scalar(select(LogRow).where(LogRow.subject_id == subject_a["id"]).order_by(LogRow.sequence))
        payload = dict(row.payload)
        payload["marker"] = '=HYPERLINK("https://example.invalid","test")'
        row.payload = payload

    preview_a = await api.get(f'templates/subjects/{subject_a["id"]}/preview')
    assert preview_a.status_code == 200, preview_a.text
    result_a = preview_a.json()
    assert result_a["email"]["subject"].startswith(f'[QRM-7001-{subject_a["id"]}]')
    assert result_a["recipient"] == "a@example.invalid"
    detected_at = datetime.fromisoformat(offense["detected_at"].replace("Z", "+00:00"))
    if detected_at.tzinfo is None:
        detected_at = detected_at.replace(tzinfo=timezone.utc)
    generated_at = datetime.fromisoformat(result_a["generated_at"].replace("Z", "+00:00"))
    assert detected_at <= generated_at <= datetime.now(timezone.utc)
    assert "&lt;img src=x" in result_a["email"]["body_html"]
    assert result_a["excel"]["row_count"] == 2
    assert result_a["excel"]["rows"][0][1].startswith("'=HYPERLINK(")
    assert "demo-a" in result_a["excel"]["rows"][0][2]
    assert "B-01" not in repr(result_a)

    preview_b = await api.get(f'templates/subjects/{subject_b["id"]}/preview')
    assert preview_b.status_code == 200, preview_b.text
    assert "B-01" in repr(preview_b.json())
    assert "A-01" not in repr(preview_b.json())

    workbook_response = await api.get(f'templates/subjects/{subject_a["id"]}/excel')
    assert workbook_response.status_code == 200
    workbook = load_workbook(BytesIO(workbook_response.content), data_only=False)
    try:
        sheet = workbook["소명자료"]
        assert sheet.max_row == 3
        assert sheet["B2"].value.startswith("'=HYPERLINK(")
        assert "demo-a" in sheet["C2"].value
    finally:
        workbook.close()

    subject_c = next(row for row in offense["subjects"] if row["user_id"] == "demo-c")
    blocked = await api.get(f'templates/subjects/{subject_c["id"]}/preview')
    assert blocked.status_code == 409 and "수신자 매핑" in blocked.text
    assert (await api.post(f'templates/mail/{clone_id}/deactivate')).json()["active"] is False
    with Session(engine) as db, db.begin():
        db.get(Subject, subject_a["id"]).status = "검토 필요"
    stale_mapping = await api.get(f'templates/subjects/{subject_a["id"]}/preview')
    assert stale_mapping.status_code == 409 and "수신자 매핑" in stale_mapping.text
