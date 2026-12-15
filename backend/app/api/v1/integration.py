import asyncio
import hashlib
import json
import ssl
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ... import diagnostics as log
from ...aql import QueryError, bounded_query, render
from ...catalog import policy_data, rule_data
from ...classification import excluded_by, classify, normalize
from ...database import DB, require
from ...models import ExceptionCondition, Extraction, LogSource, Policy, Rule, RuleMapping
from ...qradar import create_client
from ...qradar.live import RemoteError
from ...vdi import check_https, local_checks
from ...qradar.inspect import inspect, normalize_offense, offense_scope_signature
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


class ArielConfirmation(BaseModel):
    preview_id: str = Field(pattern=r"^[a-f0-9]{32}$")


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
    import os
    from urllib.parse import urlsplit
    if data.mode == "real" and not getattr(request.app.state,"fixture",False):
        if request.app.state.environment=="mock":
            raise HTTPException(403,"Mock 전용 DB입니다. 별도 검증 프로필로 실행하세요.")
        if not data.verify_ssl:
            raise HTTPException(422,"Real 환경은 TLS 인증서 검증이 필요합니다.")
        if urlsplit(data.base_url).hostname not in {h.strip().lower() for h in os.getenv("QRM_QRADAR_HOSTS","").split(",") if h.strip()}:
            raise HTTPException(403,"QRadar 허용 호스트를 먼저 설정하세요.")
    if request.app.state.collection_lock.locked() or request.app.state.rc_busy.is_set() or request.app.state.ariel_lock.locked():
        raise HTTPException(409,"수집 작업 종료 후 연결 설정을 변경하세요.")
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


def permitted_sources(db, raw, normalized, policy, *, allow_mock_default=False):
    # Description-driven policies share the same classifier as production.
    if policy.get("description_keywords"):
        result = classify(db, normalize(raw, allow_mock_default=allow_mock_default))
        plan = next((p for p in result.plans if p["id"] == policy["id"]), None)
        if result.state != "분류 완료" or not plan:
            raise QueryError(result.reason or "정책 매핑 불일치")
        return plan["sources"]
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


def policy_signature(policy):
    encoded = json.dumps(policy, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf8")).hexdigest()


def load_ariel_policy(db, data):
    if not data.policy_id:
        raise HTTPException(422, "Ariel 검색에는 정책을 선택하세요.")
    policy = policy_data(require(db, Policy, data.policy_id), require(db, Extraction, data.policy_id))
    if not policy["active"]:
        raise HTTPException(409, "비활성 정책입니다.")
    return policy


def run_probe(request, db, data, expected=None, approved_options=None, expected_policy_signature=None):
    options = request.app.state.connection
    if data.kind == "ariel" and expected is None:
        raise HTTPException(409, "Ariel 검색은 AQL 미리보기 후 별도 승인해야 합니다.")
    if approved_options is not None and options is not approved_options:
        raise HTTPException(409, "연동 설정이 변경됐습니다. 다시 미리보기 하세요.")
    if options.mode != data.mode:
        raise HTTPException(409, "연동 모드가 변경됐습니다. 화면을 다시 여세요.")
    policy = None
    if data.kind == "ariel":
        policy = load_ariel_policy(db, data)
        if expected_policy_signature and policy_signature(policy) != expected_policy_signature:
            raise HTTPException(409, "정책 설정이 변경됐습니다. 다시 미리보기 하세요.")
    client = create_client(options.mode, connection=options, demo=True,
                           transport=getattr(request.app.state, "test_transport", None))

    def authorize(raw, normalized, plan):
        return permitted_sources(db, raw, normalized, plan, allow_mock_default=options.mode == "mock")

    limited = options.mode == "real" and data.kind == "ariel"
    lock = request.app.state.ariel_lock
    if limited and not lock.acquire(blocking=False):
        raise HTTPException(409, "다른 Real 검색이 진행 중입니다. 정리 완료 후 다시 시도하세요.")
    try:
        report = asyncio.run(inspect(client, options, data, policy, authorize, expected))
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


@router.post("/ariel/preview")
def preview_ariel(data: Probe, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if data.kind != "ariel":
        raise HTTPException(422, "Ariel 미리보기 요청 형식 오류입니다.")
    if not data.offense_id:
        raise HTTPException(422, "Offense ID를 입력하세요.")
    options = request.app.state.connection
    if options.mode != data.mode:
        raise HTTPException(409, "연동 모드가 변경됐습니다. 화면을 다시 여세요.")
    policy = None
    with Session(request.app.state.engine) as db:
        policy = load_ariel_policy(db, data)
        client = create_client(options.mode, connection=options, demo=True,
                               transport=getattr(request.app.state, "test_transport", None))
        try:
            raw = asyncio.run(client.get_event(data.offense_id))
            if raw is None:
                raise HTTPException(404, "Offense를 찾을 수 없습니다.")
            normalized = normalize_offense(raw)
            if not normalized["start_time"]:
                raise HTTPException(422, "Offense 발생 시간을 확인할 수 없습니다.")
            if policy["minutes"] > options.max_minutes:
                raise HTTPException(422, "정책 조회 기간이 연동 설정 한도를 초과합니다.")
            source_ip = data.source_ip or raw.get("source_ip")
            if not isinstance(source_ip, str):
                source_ip = None
            event = {**normalize(raw, allow_mock_default=options.mode == "mock"), "source_ip": source_ip}
            sources = permitted_sources(db, raw, normalized, policy, allow_mock_default=options.mode == "mock")
            query, selected, user_id, start, end = render(
                policy, event, sources, "logs", data.user_id)
            if not user_id and data.user_id:
                raise HTTPException(422, "이 정책에는 User ID 조건이 없습니다.")
            result_limit = min(policy["max_rows"], options.max_rows)
            timeout_seconds = min(policy["timeout"], options.search_timeout)
            expected = {
                "query": query,
                "source_ids": selected,
                "user_id": user_id,
                "execution_query": bounded_query(query, selected, result_limit + 1),
                "max_rows": result_limit,
                "timeout_seconds": timeout_seconds,
                "offense_signature": offense_scope_signature(raw, normalized),
            }
        except QueryError as exc:
            raise HTTPException(422, str(exc)) from None
        except RemoteError as exc:
            raise HTTPException(502, str(exc)) from None

    now = monotonic()
    preview_id = uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=120)
    cache = request.app.state.aql_previews
    with request.app.state.aql_preview_lock:
        for key in [key for key, item in cache.items() if item["expires_at"] <= now]:
            del cache[key]
        if len(cache) >= 100:
            oldest = min(cache, key=lambda key: cache[key]["expires_at"])
            del cache[oldest]
        cache[preview_id] = {
            "probe": data.model_copy(deep=True),
            "options": options,
            "expected": expected,
            "policy_signature": policy_signature(policy),
            "expires_at": now + 120,
        }
    return {
        "preview_id": preview_id,
        "mode": options.mode,
        "offense_id": data.offense_id,
        "policy_id": policy["id"],
        "policy_name": policy["name"],
        "rule_ids": normalized["rule_ids"],
        "user_id": user_id,
        "source_ip": event["source_ip"],
        "source_ids": selected,
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "max_rows": result_limit,
        "timeout_seconds": timeout_seconds,
        "query": expected["execution_query"],
        "expires_at": expires_at.isoformat(),
    }


@router.post("/ariel/confirm")
def confirm_ariel(data: ArielConfirmation, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with request.app.state.aql_preview_lock:
        preview = request.app.state.aql_previews.pop(data.preview_id, None)
    if not preview or preview["expires_at"] <= monotonic():
        raise HTTPException(409, "미리보기가 만료되었거나 이미 사용됐습니다. 다시 미리보기 하세요.")
    options = request.app.state.connection
    if options is not preview["options"]:
        raise HTTPException(409, "연동 설정이 변경됐습니다. 다시 미리보기 하세요.")
    probe_data = preview["probe"]
    if probe_data.mode != options.mode:
        raise HTTPException(409, "연동 모드가 변경됐습니다. 다시 미리보기 하세요.")
    with Session(request.app.state.engine) as db:
        policy = load_ariel_policy(db, probe_data)
        if policy_signature(policy) != preview["policy_signature"]:
            raise HTTPException(409, "정책 설정이 변경됐습니다. 다시 미리보기 하세요.")
        return run_probe(
            request, db, probe_data, preview["expected"], approved_options=options,
            expected_policy_signature=preview["policy_signature"],
        )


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
