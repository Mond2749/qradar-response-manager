import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from ...core.config import Settings
from ...database import DB
from ...hr_jdbc import (
    JdbcRequest,
    JdbcWorkerError,
    JdbcWorkerTimeout,
    load_approved_drivers,
    run_jdbc,
)
from ... import diagnostics as log
from ...models import HRConnectionSettings
from .diagnostic import local

router = APIRouter(prefix="/hr", dependencies=[Depends(local)], tags=["인사정보 JDBC"])


class ConnectionSettings(BaseModel):
    name: str = Field("", max_length=120)
    database_type: Literal["Oracle", "Microsoft SQL Server", "MySQL", "MariaDB", "PostgreSQL", "Other"] = "Other"
    driver_id: str = Field("", max_length=64)
    jdbc_url: str = Field("", max_length=2048)
    username: str = Field("", max_length=256)
    password: SecretStr = SecretStr("")
    clear_password: bool = False
    timeout_seconds: int = Field(10, ge=1, le=120)
    max_rows: int = Field(1000, ge=1, le=10000)
    sql: str = Field("", max_length=16000)


def enabled(settings: Settings) -> bool:
    return settings.qrm_hr_jdbc_enabled


def driver_root(settings: Settings) -> Path:
    if settings.qrm_jdbc_driver_dir:
        return Path(settings.qrm_jdbc_driver_dir)
    default = Path(os.getenv("QRM_DATA", os.getcwd())) / "jdbc-drivers"
    return default


def public(settings: ConnectionSettings, runtime: Settings) -> dict:
    return {
        "enabled": enabled(runtime),
        "name": settings.name,
        "database_type": settings.database_type,
        "driver_id": settings.driver_id,
        "jdbc_url": settings.jdbc_url,
        "username": settings.username,
        "has_password": bool(settings.password.get_secret_value()),
        "timeout_seconds": settings.timeout_seconds,
        "max_rows": settings.max_rows,
        "sql": settings.sql,
    }


def saved_settings(db, request: Request) -> ConnectionSettings:
    row = db.get(HRConnectionSettings, 1)
    if row is None:
        return request.app.state.hr_connection
    return ConnectionSettings(
        name=row.name,
        database_type=row.database_type,
        driver_id=row.driver_id,
        jdbc_url=row.jdbc_url,
        username=row.username,
        password=request.app.state.hr_connection.password,
        timeout_seconds=row.timeout_seconds,
        max_rows=row.max_rows,
        sql=row.sql,
    )


def require_enabled(settings: Settings) -> None:
    if not enabled(settings):
        raise HTTPException(503, "JDBC 연동은 운영자가 격리 환경에서 명시적으로 활성화해야 합니다.")


def allowed_jdbc_host(settings: ConnectionSettings, runtime: Settings) -> str:
    patterns = {
        "Oracle": r"(?i)^jdbc:oracle:thin:@(?:tcps://|//)(?:\[([0-9a-f:]+)\]|([^/:;]+))(?::\d+)?(?:/|$)",
        "Microsoft SQL Server": r"(?i)^jdbc:sqlserver://(?:\[([0-9a-f:]+)\]|([^/:;]+))(?::\d+)?(?:;|$)",
        "MySQL": r"(?i)^jdbc:mysql://(?:\[([0-9a-f:]+)\]|([^/:;]+))(?::\d+)?(?:/|$)",
        "MariaDB": r"(?i)^jdbc:mariadb://(?:\[([0-9a-f:]+)\]|([^/:;]+))(?::\d+)?(?:/|$)",
        "PostgreSQL": r"(?i)^jdbc:postgresql://(?:\[([0-9a-f:]+)\]|([^/:;]+))(?::\d+)?(?:/|$)",
    }
    pattern = patterns.get(settings.database_type)
    match = re.match(pattern, settings.jdbc_url) if pattern else None
    if not match:
        raise HTTPException(422, "지원 DB의 JDBC URL 형식을 확인하세요.")
    host_value = match.group(1) or match.group(2)
    if not host_value:
        raise HTTPException(422, "JDBC URL에서 DB 호스트를 확인할 수 없습니다.")
    host = host_value.rstrip(".").casefold()
    allowed = {value.strip().rstrip(".").casefold()
               for value in runtime.qrm_hr_allowed_hosts.split(",") if value.strip()}
    if host not in allowed:
        raise HTTPException(403, "JDBC 연결 대상이 관리자의 내부 호스트 허용 목록에 없습니다.")
    return host


def require_tls_options(settings: ConnectionSettings) -> None:
    url = settings.jdbc_url.casefold()
    secure = {
        "Oracle": (r"@tcps://", r"[?&;]oracle\.net\.ssl_server_dn_match=true(?:[&;]|$)"),
        "Microsoft SQL Server": (r"[;?&]encrypt=true(?:[;&]|$)",
                                 r"[;?&]trustservercertificate=false(?:[;&]|$)"),
        "MySQL": (r"[?&;]sslmode=verify_identity(?:[&;]|$)",),
        "MariaDB": (r"[?&;]sslmode=verify-full(?:[&;]|$)",),
        "PostgreSQL": (r"[?&;]sslmode=verify-full(?:[&;]|$)",),
    }
    requirements = secure.get(settings.database_type)
    if not requirements or not all(re.search(pattern, url) for pattern in requirements):
        raise HTTPException(422, "Driver별 TLS 인증서와 호스트명 검증 설정이 필요합니다.")


def approved_driver(request: Request, settings: ConnectionSettings):
    try:
        drivers = load_approved_drivers(request.app.state.hr_driver_root)
    except (OSError, ValueError):
        raise HTTPException(503, "JDBC Driver registry를 확인할 수 없습니다.") from None
    driver = next((item for item in drivers if item.id == settings.driver_id), None)
    if not driver or driver.status != "승인됨" or driver.database_type != settings.database_type:
        raise HTTPException(409, "승인된 JDBC Driver를 확인하세요.")
    if not settings.jdbc_url or not settings.username or not settings.password.get_secret_value():
        raise HTTPException(422, "JDBC URL, 사용자명 및 비밀번호를 설정하세요.")
    runtime = request.app.state.settings
    allowed_jdbc_host(settings, runtime)
    require_tls_options(settings)
    return JdbcRequest(
        jdbc_url=settings.jdbc_url,
        driver_class=driver.driver_class,
        driver_jar=driver.jar,
        driver_root=request.app.state.hr_driver_root,
        expected_sha256=driver.sha256,
        username=settings.username,
        password=settings.password,
        timeout_seconds=settings.timeout_seconds,
        max_rows=settings.max_rows,
        sql=settings.sql,
        java_home=runtime.qrm_java_home,
        worker_classes=runtime.qrm_jdbc_worker_classes,
    ), driver


@router.get("/settings")
def read_settings(db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return public(saved_settings(db, request), request.app.state.settings)


@router.put("/settings")
def update_settings(data: ConnectionSettings, db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    previous = request.app.state.hr_connection
    if data.clear_password:
        password = SecretStr("")
    elif not data.password.get_secret_value():
        password = previous.password
    else:
        password = data.password
    data = data.model_copy(update={"password": password, "clear_password": False})

    row = db.get(HRConnectionSettings, 1)
    if row is None:
        row = HRConnectionSettings(id=1)
        db.add(row)
    for field in ("name", "database_type", "driver_id", "jdbc_url", "username",
                  "timeout_seconds", "max_rows", "sql"):
        setattr(row, field, getattr(data, field))
    db.flush()
    db.commit()
    request.app.state.hr_connection = data
    log.event("hr_jdbc", "CONFIG_UPDATED", "INFO", driver_id=data.driver_id,
              database_type=data.database_type)
    return public(data, request.app.state.settings)


@router.get("/drivers")
def drivers(request: Request):
    try:
        registered = load_approved_drivers(request.app.state.hr_driver_root)
    except (OSError, ValueError):
        raise HTTPException(503, "JDBC Driver registry를 확인할 수 없습니다.") from None
    return [
        {"id": driver.id, "name": driver.name, "database_type": driver.database_type,
         "driver_class": driver.driver_class, "version": driver.version, "jar": driver.jar.name,
         "sha256": driver.sha256, "status": driver.status}
        for driver in registered
    ]


@router.post("/test")
def test_connection(db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    require_enabled(request.app.state.settings)
    settings = saved_settings(db, request)
    jdbc_request, driver = approved_driver(request, settings)
    try:
        result = run_jdbc(replace(jdbc_request, sql=""))
    except JdbcWorkerTimeout as exc:
        log.event("hr_jdbc", "CONNECT_TIMEOUT", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(504, str(exc)) from exc
    except (JdbcWorkerError, ValueError):
        log.event("hr_jdbc", "CONNECT_FAILED", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(502, "JDBC 연결 진단에 실패했습니다.") from None
    log.event("hr_jdbc", "CONNECT_OK", "INFO", driver_id=settings.driver_id,
              database=result["database_product"], driver_version=result["driver_version"])
    return {
        "success": True,
        "database_product": result["database_product"],
        "database_version": result["database_version"],
        "driver_version": result["driver_version"],
        "driver_name": driver.name,
    }


@router.post("/query-test")
def query_test(db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    require_enabled(request.app.state.settings)
    settings = saved_settings(db, request)
    jdbc_request, _ = approved_driver(request, settings)
    try:
        result = run_jdbc(jdbc_request)
    except JdbcWorkerTimeout as exc:
        log.event("hr_jdbc", "QUERY_TIMEOUT", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(504, str(exc)) from exc
    except (JdbcWorkerError, ValueError):
        log.event("hr_jdbc", "QUERY_FAILED", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(502, "인사정보 조회 시험에 실패했습니다.") from None
    log.event("hr_jdbc", "QUERY_OK", "INFO", driver_id=settings.driver_id,
              count=result["count"], columns=len(result["columns"]))
    return {
        "columns": result["columns"],
        "types": result["types"],
        "sample": result["rows"][:3],
        "count": result["count"],
    }
