import hashlib
import os
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import delete, select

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
from ...models import (
    Employee,
    HRConnectionSettings,
    HRStagedEmployee,
    HRSyncRun,
    Offense,
    Roster,
    Subject,
)
from ...roster import Directory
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
    field_mapping: dict[str, str] = Field(default_factory=dict)

    @field_validator("field_mapping")
    @classmethod
    def ignore_legacy_position(cls, mapping):
        return {key:value for key,value in mapping.items() if key != "position"}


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
        "field_mapping": settings.field_mapping,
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
        field_mapping=row.field_mapping,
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
    if re.search(r"(?i)(password|passwd|pwd|secret|token|username|user|uid)\s*=",data.jdbc_url):
        raise HTTPException(422,"JDBC URL에 인증정보를 넣지 마세요.")
    if (data.jdbc_url,data.driver_id,data.username)!=(previous.jdbc_url,previous.driver_id,previous.username):
        previous=ConnectionSettings()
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
                  "timeout_seconds", "max_rows", "sql", "field_mapping"):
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
        "count": result["count"],
    }


def _record_sync_failure(db, settings: ConnectionSettings, reason: str) -> HRSyncRun:
    run = HRSyncRun(
        status="failed",
        driver_id=settings.driver_id,
        query_sha256=hashlib.sha256(settings.sql.encode("utf-8")).hexdigest(),
        field_mapping=settings.field_mapping,
        failure_reason=reason,
        trace_id=log.TRACE.get(),
    )
    db.add(run)
    db.commit()
    log.event("hr_jdbc", "SYNC_FAILED", "ERROR", driver_id=settings.driver_id,
              reason=reason, trace_id=run.trace_id)
    return run


def _validate_field_mapping(mapping: dict[str, str]) -> None:
    required = {"user_id", "user_name", "email"}
    if (not required <= set(mapping) <= required | {"department"} or any(not value.strip() for value in mapping.values())
            or len(set(mapping.values())) != len(mapping)):
        raise HTTPException(422, "사용자 ID, 이름, 이메일에 서로 다른 조회 컬럼을 지정하세요.")


@router.post("/sync/preview")
def preview_sync(db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    require_enabled(request.app.state.settings)
    settings = saved_settings(db, request)
    try:
        _validate_field_mapping(settings.field_mapping)
        jdbc_request, driver = approved_driver(request, settings)
        result = run_jdbc(jdbc_request)
    except JdbcWorkerTimeout as exc:
        _record_sync_failure(db, settings, "QUERY_TIMEOUT")
        log.event("hr_jdbc", "SYNC_TIMEOUT", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(504, "인사정보 조회 제한 시간을 초과했습니다.") from exc
    except JdbcWorkerError as exc:
        _record_sync_failure(db, settings, "QUERY_FAILED")
        log.event("hr_jdbc", "SYNC_QUERY_FAILED", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(502, "인사정보 조회에 실패했습니다.") from exc
    except ValueError as exc:
        _record_sync_failure(db, settings, "QUERY_INVALID")
        log.event("hr_jdbc", "SYNC_QUERY_INVALID", "ERROR", driver_id=settings.driver_id)
        raise HTTPException(422, "인사정보 조회 설정을 확인하세요.") from exc
    except HTTPException as exc:
        _record_sync_failure(db, settings, "CONFIGURATION_INVALID")
        raise exc

    columns = result.get("columns")
    rows = result.get("rows")
    if (not isinstance(columns, list) or not all(isinstance(column, str) for column in columns)
            or len(set(columns)) != len(columns) or not isinstance(rows, list)):
        _record_sync_failure(db, settings, "RESULT_INVALID")
        raise HTTPException(502, "인사정보 조회 결과 형식이 올바르지 않습니다.")
    if not set(settings.field_mapping.values()).issubset(columns):
        _record_sync_failure(db, settings, "FIELD_MAPPING_MISMATCH")
        raise HTTPException(422, "저장된 필드 매핑이 조회 결과와 일치하지 않습니다.")

    indexes = {key: columns.index(value) for key, value in settings.field_mapping.items()}
    run = HRSyncRun(
        status="staged",
        driver_id=driver.id,
        query_sha256=hashlib.sha256(settings.sql.encode("utf-8")).hexdigest(),
        field_mapping=dict(settings.field_mapping),
        row_count=len(rows),
        trace_id=log.TRACE.get(),
    )
    db.add(run)
    db.flush()
    invalid_rows = []
    staged_count = 0
    for row_number, values in enumerate(rows, start=1):
        if not isinstance(values, list) or len(values) != len(columns):
            invalid_rows.append(row_number)
            continue
        mapped = {
            key: str(values[indexes[key]]).strip() if values[indexes[key]] is not None else ""
            for key in indexes
        }
        if not mapped["user_id"] or not mapped["user_name"]:
            invalid_rows.append(row_number)
            continue
        db.add(HRStagedEmployee(
            run_id=run.id,
            row_number=row_number,
            department=mapped.get("department",""),
            user_id=mapped["user_id"],
            user_name=mapped["user_name"],
            email=mapped["email"],
        ))
        staged_count += 1
    run.staged_count = staged_count
    run.invalid_count = len(invalid_rows)
    run.invalid_row_numbers = invalid_rows[:50]
    log.event("hr_jdbc", "SYNC_STAGED", "INFO", driver_id=driver.id, run_id=run.id,
              rows=run.row_count, staged=staged_count, invalid=run.invalid_count)
    return {
        "id": run.id,
        "status": run.status,
        "row_count": run.row_count,
        "staged_count": run.staged_count,
        "invalid_count": run.invalid_count,
        "invalid_row_numbers": run.invalid_row_numbers,
        "trace_id": run.trace_id,
    }


@router.post("/sync/{run_id}/confirm")
def confirm_sync(run_id: int, db: DB, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    require_enabled(request.app.state.settings)
    run = db.get(HRSyncRun, run_id)
    if run is None:
        raise HTTPException(404, "수집 작업을 찾을 수 없습니다.")
    if run.status != "staged":
        raise HTTPException(409, "대기 중인 수집 작업만 반영할 수 있습니다.")
    if run.invalid_count:
        raise HTTPException(409, "검증 실패 행이 있어 인사정보를 반영할 수 없습니다.")
    staged = db.scalars(
        select(HRStagedEmployee).where(HRStagedEmployee.run_id == run.id)
        .order_by(HRStagedEmployee.row_number)
    ).all()
    if not staged or len(staged) != run.staged_count:
        raise HTTPException(409, "검증된 대기 자료가 없어 반영할 수 없습니다.")

    manual = {e.user_id:e for e in Directory(db).rows if e.manual}
    if len({e.user_id for e in staged}) != len(staged):
        raise HTTPException(409, "중복 사번을 확인하세요.")
    if any(e.user_id in manual and manual[e.user_id].user_name!=e.user_name for e in staged):
        raise HTTPException(409,"수동 등록 사용자의 이름이 일치하지 않습니다.")
    roster = Roster(columns={k:v for k,v in run.field_mapping.items() if k != "position"})
    db.add(roster)
    db.flush()
    db.add_all(
        Employee(
            roster_id=roster.id,
            user_id=row.user_id,
            user_name=row.user_name,
            email=row.email, department=row.department,
            manual=getattr(row,"manual",False),
        )
        for row in [*manual.values(),*(r for r in staged if r.user_id not in manual)]
    )
    db.flush()
    directory = Directory(db)
    for subject in db.scalars(
        select(Subject).join(Offense).where(Offense.status == "수집 완료")
    ):
        directory.apply(subject)
    db.execute(delete(HRStagedEmployee).where(HRStagedEmployee.run_id == run.id))
    run.status = "completed"
    run.completed_at = datetime.now(timezone.utc)
    db.flush()
    db.commit()
    issues = sum(directory.resolve(row.user_id, row.user_name)[1] != "정상"
                 for row in directory.rows)
    log.event("hr_jdbc", "SYNC_COMPLETED", "INFO", driver_id=run.driver_id,
              run_id=run.id, rows=run.staged_count, issues=issues)
    return {"id": run.id, "status": run.status, "count": run.staged_count, "issues": issues}


@router.post("/sync/{run_id}/cancel")
def cancel_sync(run_id: int, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    run = db.get(HRSyncRun, run_id)
    if run is None:
        raise HTTPException(404, "수집 작업을 찾을 수 없습니다.")
    if run.status != "staged":
        raise HTTPException(409, "대기 중인 수집 작업만 취소할 수 있습니다.")
    db.execute(delete(HRStagedEmployee).where(HRStagedEmployee.run_id == run.id))
    run.status = "cancelled"
    run.completed_at = datetime.now(timezone.utc)
    db.commit()
    log.event("hr_jdbc", "SYNC_CANCELLED", "INFO", run_id=run.id)
    return {"id": run.id, "status": run.status}


@router.get("/sync/history")
def sync_history(db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    runs = db.scalars(select(HRSyncRun).order_by(
        HRSyncRun.created_at.desc(), HRSyncRun.id.desc()
    ).limit(50))
    return [
        {
            "id": run.id,
            "status": run.status,
            "driver_id": run.driver_id,
            "query_sha256": run.query_sha256,
            "field_mapping": {k:v for k,v in run.field_mapping.items() if k != "position"},
            "row_count": run.row_count,
            "staged_count": run.staged_count,
            "invalid_count": run.invalid_count,
            "invalid_row_numbers": run.invalid_row_numbers,
            "trace_id": run.trace_id,
            "failure_reason": run.failure_reason,
            "created_at": run.created_at,
            "completed_at": run.completed_at,
        }
        for run in runs
    ]
