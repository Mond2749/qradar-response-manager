import hashlib
import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1 import hr as hr_api
from app.api.v1.diagnostic import local
from app.api.v1.hr import ConnectionSettings, allowed_jdbc_host, require_tls_options
from app.hr_jdbc import JdbcWorkerTimeout
from app.core.config import Settings
from app.models import HRStagedEmployee
from fastapi import HTTPException


def configure_synthetic_driver(application, tmp_path):
    jar = tmp_path / "synthetic-postgres.jar"
    jar.write_bytes(b"synthetic driver")
    digest = hashlib.sha256(jar.read_bytes()).hexdigest()
    (tmp_path / "approved-drivers.json").write_text(json.dumps([{
        "id": "sample-postgres",
        "name": "Synthetic PostgreSQL",
        "database_type": "PostgreSQL",
        "driver_class": "org.example.jdbc.Driver",
        "version": "0.0-example",
        "jar": jar.name,
        "sha256": digest,
    }]), encoding="utf-8")
    application.state.hr_driver_root = tmp_path
    application.state.settings.qrm_hr_jdbc_enabled = True
    application.state.settings.qrm_hr_allowed_hosts = "hr-db.example.invalid"


async def save_synthetic_hr_settings(api, mapping):
    response = await api.put("hr/settings", json={
        "name": "Synthetic HR",
        "database_type": "PostgreSQL",
        "driver_id": "sample-postgres",
        "jdbc_url": "jdbc:postgresql://hr-db.example.invalid:5432/hr?sslmode=verify-full",
        "username": "synthetic-reader",
        "password": "synthetic-secret",
        "timeout_seconds": 5,
        "max_rows": 100,
        "sql": "SELECT EMP_ID, EMP_NAME, EMAIL FROM VW_EMPLOYEE",
        "field_mapping": mapping,
    })
    assert response.status_code == 200


@pytest.mark.anyio
async def test_hr_jdbc_settings_keep_password_private_and_default_to_disabled(api, application):
    application.state.settings.qrm_hr_jdbc_enabled = False
    application.dependency_overrides[local] = lambda: None
    settings = await api.get("hr/settings")
    assert settings.status_code == 200 and settings.headers["cache-control"] == "no-store"
    assert settings.json()["enabled"] is False
    assert settings.json()["has_password"] is False
    assert "password" not in settings.json()
    update = await api.put("hr/settings", json={"password": "synthetic-secret"})
    assert update.status_code == 200 and "synthetic-secret" not in update.text
    assert (await api.post("hr/test")).status_code == 503
    assert (await api.get("hr/drivers")).json() == []


@pytest.mark.anyio
async def test_hr_jdbc_configuration_does_not_return_credentials_or_connect(api, application):
    application.state.settings.qrm_hr_jdbc_enabled = True
    application.dependency_overrides[local] = lambda: None
    config = {
        "name": "Synthetic HR",
        "database_type": "Other",
        "driver_id": "unregistered",
        "jdbc_url": "jdbc:fake:synthetic",
        "username": "synthetic-reader",
        "password": "synthetic-secret",
        "timeout_seconds": 5,
        "max_rows": 100,
        "sql": "SELECT EMP_ID FROM VW_EMPLOYEE",
    }
    saved = await api.put("hr/settings", json=config)
    assert saved.status_code == 200
    assert saved.json()["has_password"] is True
    assert "synthetic-secret" not in saved.text
    assert (await api.get("hr/settings")).json()["has_password"] is True
    assert (await api.post("hr/test")).status_code == 409
    cleared = await api.put("hr/settings", json={"clear_password": True})
    assert cleared.status_code == 200 and cleared.json()["has_password"] is False


@pytest.mark.anyio
async def test_hr_jdbc_settings_persist_without_password(api, application):
    application.dependency_overrides[local] = lambda: None
    config = {
        "name": "Synthetic HR",
        "database_type": "PostgreSQL",
        "driver_id": "sample-postgres",
        "jdbc_url": "jdbc:postgresql://hr-db.example.invalid:5432/hr?sslmode=verify-full",
        "username": "synthetic-reader",
        "password": "synthetic-secret",
        "timeout_seconds": 7,
        "max_rows": 250,
        "sql": "SELECT EMP_ID, EMP_NAME, EMAIL FROM VW_EMPLOYEE",
    }
    saved = await api.put("hr/settings", json=config)
    assert saved.status_code == 200 and saved.json()["has_password"] is True

    application.state.hr_connection = ConnectionSettings()
    restored = await api.get("hr/settings")
    assert restored.status_code == 200
    assert restored.json()["name"] == config["name"]
    assert restored.json()["jdbc_url"] == config["jdbc_url"]
    assert restored.json()["sql"] == config["sql"]
    assert restored.json()["has_password"] is False


@pytest.mark.anyio
async def test_hr_sync_stages_validated_rows_and_preserves_case_progress(
        api, application, monkeypatch, tmp_path):
    application.dependency_overrides[local] = lambda: None
    configure_synthetic_driver(application, tmp_path)
    rows = [
        ["demo-a", "가상대상 A", "a@example.invalid"],
        ["demo-b", "가상대상 B", "b@example.invalid"],
        ["", "invalid row", ""],
    ]
    monkeypatch.setattr(hr_api, "run_jdbc", lambda _: {
        "columns": ["EMP_ID", "EMP_NAME", "EMAIL"],
        "types": ["VARCHAR"] * 3,
        "rows": rows,
        "count": len(rows),
    })
    await save_synthetic_hr_settings(api, {
        "user_id": "EMP_ID", "user_name": "EMP_NAME", "email": "EMAIL",
    })
    query = await api.post("hr/query-test")
    assert query.status_code == 200
    assert "sample" not in query.json() and "rows" not in query.json()
    assert "demo-a" not in query.text and "a@example.invalid" not in query.text

    await api.post("offenses/collect")
    cases = (await api.get("offenses/7001")).json()["subjects"]
    target = next(row for row in cases if row["user_id"] == "demo-a")
    changed = await api.patch("subjects/progress", json={
        "targets": [{"id": target["id"], "version": target["progress_version"]}],
        "progress": "소명 진행 중",
        "reason": "합성 테스트",
        "review_comment": "HR 갱신 후에도 보존",
    })
    assert changed.status_code == 200

    staged = await api.post("hr/sync/preview")
    assert staged.status_code == 200
    assert staged.json()["row_count"] == 3
    assert staged.json()["staged_count"] == 2
    assert staged.json()["invalid_count"] == 1
    assert "demo-a" not in staged.text and "a@example.invalid" not in staged.text
    blocked = await api.post(f"hr/sync/{staged.json()['id']}/confirm")
    assert blocked.status_code == 409
    cancelled = await api.post(f"hr/sync/{staged.json()['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    with Session(application.state.engine) as db:
        assert db.scalars(select(HRStagedEmployee)).all() == []

    rows.pop()
    clean_stage = await api.post("hr/sync/preview")
    assert clean_stage.status_code == 200 and clean_stage.json()["invalid_count"] == 0
    applied = await api.post(f"hr/sync/{clean_stage.json()['id']}/confirm")
    assert applied.status_code == 200
    assert applied.json()["count"] == 2
    repeated = await api.post(f"hr/sync/{clean_stage.json()['id']}/confirm")
    assert repeated.status_code == 409
    with Session(application.state.engine) as db:
        assert db.scalars(select(HRStagedEmployee)).all() == []
    updated = (await api.get(f"offenses/7001/subjects/{target['id']}")).json()
    assert updated["status"] == "정상"
    assert updated["progress"] == "소명 진행 중"
    assert updated["review_comment"] == "HR 갱신 후에도 보존"

    def timeout(_):
        raise JdbcWorkerTimeout("synthetic timeout")

    monkeypatch.setattr(hr_api, "run_jdbc", timeout)
    failed = await api.post("hr/sync/preview")
    assert failed.status_code == 504
    assert failed.headers.get("x-request-id")
    history = (await api.get("hr/sync/history")).json()
    assert [item["status"] for item in history[:3]] == ["failed", "completed", "cancelled"]
    assert history[0]["failure_reason"] == "QUERY_TIMEOUT"
    assert all(item["trace_id"] for item in history[:3])


def test_hr_jdbc_requires_an_exact_internal_host_allowlist(monkeypatch):
    settings = ConnectionSettings(
        database_type="PostgreSQL",
        jdbc_url="jdbc:postgresql://hr-db.example.invalid:5432/hr?sslmode=verify-full",
    )
    runtime = Settings(qrm_hr_allowed_hosts="hr-db.example.invalid")
    assert allowed_jdbc_host(settings, runtime) == "hr-db.example.invalid"
    with pytest.raises(HTTPException) as error:
        allowed_jdbc_host(settings, Settings())
    assert error.value.status_code == 403


def test_hr_jdbc_requires_explicit_driver_tls_verification_options():
    settings = ConnectionSettings(
        database_type="PostgreSQL",
        jdbc_url="jdbc:postgresql://hr-db.example.invalid:5432/hr?sslmode=verify-full",
    )
    require_tls_options(settings)
    with pytest.raises(HTTPException) as error:
        require_tls_options(settings.model_copy(update={
            "jdbc_url": "jdbc:postgresql://hr-db.example.invalid:5432/hr?sslmode=disable"
        }))
    assert error.value.status_code == 422
    with pytest.raises(HTTPException):
        require_tls_options(settings.model_copy(update={"database_type": "Other"}))
