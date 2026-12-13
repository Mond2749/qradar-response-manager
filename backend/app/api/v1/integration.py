import asyncio
import ssl
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ... import diagnostics as log
from ...aql import QueryError
from ...catalog import policy_data, rule_data
from ...classification import excluded_by
from ...database import DB, require
from ...models import ExceptionCondition, Extraction, LogSource, Policy, Rule, RuleMapping
from ...qradar import create_client
from ...vdi import check_https, local_checks
from ...qradar.inspect import inspect
from ...qradar.options import Options

router = APIRouter(prefix="/integration", tags=["QRadar 연동 시험"])


class Probe(BaseModel):
    kind: Literal["auth", "offenses", "sources", "rules", "ariel"]
    mode: Literal["real", "mock"]
    offense_id: int | None = Field(None, gt=0, le=2147483647)
    policy_id: int | None = None
    user_id: str | None = Field(None, max_length=128)
    source_ip: str | None = Field(None, max_length=45)
    offset: int = Field(0, ge=0, le=1000000)


class Selection(BaseModel):
    kind: Literal["rules", "sources"]
    mode: Literal["real", "mock"]
    offset: int = Field(0, ge=0, le=1000000)
    ids: list[int] = Field(min_length=1, max_length=100)


def safe(data, secret):
    if not secret:
        return data
    if isinstance(data, str):
        return data.replace(secret, "***")
    if isinstance(data, list):
        return [safe(item, secret) for item in data]
    if isinstance(data, dict):
        return {safe(k, secret): safe(v, secret) for k, v in data.items()}
    return data


@router.get("/settings")
def settings(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.connection.public()


@router.put("/settings")
def change(data: Options, request: Request):
    previous = request.app.state.connection
    if data.base_url and data.base_url == previous.base_url:
        if "token" not in data.model_fields_set:
            data = data.model_copy(update={"token": previous.token})
        if "ca_pem" not in data.model_fields_set:
            data = data.model_copy(update={"ca_pem": previous.ca_pem})
    if data.mode == "real" and (not data.base_url or not data.token.get_secret_value()):
        raise HTTPException(422, "Real 모드에는 HTTPS 콘솔 주소와 해당 주소 전용 SEC 토큰이 필요합니다.")
    try:
        if data.ca_pem:
            data.model_copy(update={"verify_ssl": True}).ssl_context()
    except (ValueError, ssl.SSLError):
        raise HTTPException(422, "CA 인증서의 PEM 형식을 확인하세요.") from None
    request.app.state.last_checks = {}
    request.app.state.connection = data
    return data.public()


def permitted_sources(db, raw, normalized, policy):
    candidates = set(policy["source_ids"]) & set(normalized["logsource_ids"])
    if not candidates:
        return []
    active = set(db.scalars(select(LogSource.id).where(
        LogSource.id.in_(candidates), LogSource.active, LogSource.service_id == policy["service_id"])))
    rules = {r["id"]: r for r in rule_data(db) if r["state"] in ("직접 매핑", "자동 매핑")
             and r["candidates"][0]["policy_id"] == policy["id"]}
    conditions = db.scalars(select(ExceptionCondition).filter_by(active=True).order_by(
        ExceptionCondition.rule_id.is_(None), ExceptionCondition.id)).all()
    event = {"rules": normalized["rule_ids"], "description": str(raw.get("description", ""))}
    # 소스와 룰의 배열 순서는 관계를 보장하지 않는다. 명시한 정책 범위만 허용한다.
    permitted = set()
    for entry in raw.get("rules") or []:
        item = entry if isinstance(entry, dict) else {"id": entry}
        rid = item.get("id")
        if type(rid) is not int or rid not in rules:
            continue
        for sid in active:
            if item.get("source_id") is not None and item["source_id"] != sid:
                continue
            rule = {"id": rid, "name": str(item.get("name") or rules[rid]["name"]), "source_id": sid,
                    "mock_default": item.get("mock_default", False)}
            if not excluded_by(rule, event, conditions):
                permitted.add(sid)
    if not permitted:
        raise QueryError("제외 대상 또는 활성 정책과 일치하는 룰·로그소스가 없습니다.")
    return sorted(permitted)


def run_probe(request, db, data):
    options = request.app.state.connection
    if options.mode != data.mode:
        raise HTTPException(409, "연동 모드가 변경됐습니다. 화면을 다시 여세요.")
    policy = None
    if data.kind == "ariel" and data.policy_id:
        policy = policy_data(require(db, Policy, data.policy_id), require(db, Extraction, data.policy_id))
        if not policy["active"]:
            raise HTTPException(409, "비활성 정책입니다.")
    client = create_client(options.mode, connection=options, demo=True,
                           transport=getattr(request.app.state, "test_transport", None))

    def authorize(raw, normalized, plan):
        return permitted_sources(db, raw, normalized, plan)

    limited = options.mode == "real" and data.kind == "ariel"
    lock = request.app.state.ariel_lock
    if limited and not lock.acquire(blocking=False):
        raise HTTPException(409, "다른 Real 검색이 진행 중입니다. 정리 완료 후 다시 시도하세요.")
    try:
        report = asyncio.run(inspect(client, options, data, policy, authorize))
        if request.app.state.connection is options:
            checks = request.app.state.last_checks
            if data.kind=="auth":
                checks["API 인증"] = "성공" if report["success"] else "실패"
                versions = report.get("versions",[])
                checks["API 버전"] = ("미확인" if not versions or not options.version else
                                     "지원" if options.version in versions else "불일치")
                if checks["API 버전"]=="불일치":
                    log.event("qradar_api","VERSION","ERROR",version=options.version,mode=options.mode)
            if data.kind=="ariel":
                checks["Ariel Search"] = "성공" if report["success"] else "실패"
            if report.get("http_status")==401:
                checks["API 인증"]="실패 · 401"
            if "버전" in (report.get("error") or ""):
                checks["API 버전"]="불일치 또는 미설정"
        report = safe(report, options.token.get_secret_value())
        report["trace_id"] = log.TRACE.get()
        return report
    finally:
        if limited:
            lock.release()


@router.post("/probe")
def probe(data: Probe, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with Session(request.app.state.engine) as db:
        report = run_probe(request, db, data)
        for item in report.get("items", []):
            rules = data.kind == "rules"
            row = db.get(Rule if rules else LogSource, item["id"])
            item["state"] = "신규" if not row else ("변경" if row.name != item["name"] else "동일")
            item["local_name"] = row.name if row else None
            item["mapped"] = bool(row and (db.scalar(select(RuleMapping.rule_id).filter_by(
                rule_id=row.id)) if rules else row.service_id))
        return report


@router.post("/register")
def register(data: Selection, request: Request, db: DB):
    if request.app.state.empty_profile and data.mode == "mock":
        raise HTTPException(409, "Mock 항목은 별도의 시연 DB에서 등록하세요.")
    report = run_probe(request, db, Probe(kind=data.kind, mode=data.mode, offset=data.offset))
    if not report["success"]:
        raise HTTPException(409, report["error"])
    page = {r["id"]: r["name"] for r in report["items"]}
    if not set(data.ids) <= page.keys():
        raise HTTPException(409, "선택한 항목을 다시 확인하세요.")
    count = 0
    for key in set(data.ids):
        if not 0 < key <= 2147483647 or not page[key].strip() or len(page[key]) > 150:
            raise HTTPException(422, "ID 또는 이름 형식 오류")
        if data.kind == "rules" and not db.get(Rule, key):
            db.add(Rule(id=key, name=page[key]))
        elif data.kind == "sources" and not db.get(LogSource, key):
            db.add(LogSource(id=key, name=page[key], action="미분류"))
        else:
            continue
        count += 1
    return {"added": count}


class Preflight(BaseModel):
    address: str = Field("", max_length=512)


@router.post("/preflight")
def preflight(data: Preflight, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    state = request.app.state
    if data.address.strip():
        if state.connection.mode != "real" or not state.connection.base_url:
            raise HTTPException(409, "Real 모드에서 QRadar Console 주소를 먼저 설정하세요.")
        address = data.address.strip()
        try:
            requested = Options(base_url=address if "://" in address else "https://" + address).base_url
        except ValidationError:
            raise HTTPException(422, "HTTPS QRadar Console 주소를 확인하세요.") from None
        if requested != state.connection.base_url:
            raise HTTPException(409, "저장된 QRadar Console 주소만 점검할 수 있습니다.")
        results = check_https(state.connection.base_url, state.connection)
        state.last_checks.update({"TCP 443":results.get("TCP 443","미확인"),
                                  "HTTPS 인증서":results.get("HTTPS 인증서","미확인")})
        return results
    results = local_checks(state.settings.backend_port, state.settings.postgres_port)
    results["Backend"] = "실행 중"
    results["데이터 모드"] = "빈 DB · 업무 시험" if state.empty_profile else "Mock 시연"
    try:
        with state.engine.connect() as connection:
            results["PostgreSQL"] = "연결 성공 · " + connection.scalar(text("show server_version"))
    except SQLAlchemyError:
        log.event("postgresql","DB_ERROR","ERROR")
        results["PostgreSQL"] = "연결 실패 또는 버전 확인 불가"
    return results
