import pytest

from app.api.v1.diagnostic import local
from app.api.v1.hr import ConnectionSettings, allowed_jdbc_host, require_tls_options
from app.core.config import Settings
from fastapi import HTTPException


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
