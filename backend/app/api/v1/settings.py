import asyncio
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from ...aql import QueryError, execute
from ...catalog import Name, PolicyInput, refresh_keywords
from ...classification import classify, normalize, refresh_exclusions
from ...database import DB, require
from ...mock_query import run_select
from ...models import ExceptionCondition, Execution, LogSource, PolicySource, Rule, Offense, Service

router = APIRouter(tags=["시스템 설정과 AQL"])
ID = Annotated[int, Field(gt=0, le=2147483647)]


class SourceInput(BaseModel):
    id: ID
    name: Name
    source_type: str = Field("", max_length=150)
    action: Name
    service_id: ID | None = None
    active: bool = True


@router.get("/log-sources")
def sources(db: DB):
    return db.scalars(select(LogSource).order_by(LogSource.id)).all()


@router.post("/log-sources", status_code=201)
def add_source(data: SourceInput, db: DB):
    db.add(LogSource(**data.model_dump()))
    return {"id": data.id}


@router.put("/log-sources/{key}")
def edit_source(key: int, data: SourceInput, db: DB):
    row = require(db, LogSource, key)
    if data.id != key:
        raise HTTPException(422, "로그소스 ID는 변경할 수 없습니다.")
    if data.service_id != row.service_id and db.scalar(select(PolicySource.policy_id).filter_by(source_id=key)):
        raise HTTPException(409, "연결된 정책에서 로그소스를 먼저 해제하세요.")
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    return {"id": data.id}


class BulkMapping(BaseModel):
    source_ids: list[ID] = Field(min_length=1, max_length=500)
    service_id: ID | None


@router.post("/log-sources/mapping")
def bulk_mapping(data: BulkMapping, db: DB):
    if data.service_id:
        require(db, Service, data.service_id)
    ids = set(data.source_ids)
    for key in sorted(ids):
        row = require(db, LogSource, key)
        if row.service_id != data.service_id and db.scalar(select(PolicySource.policy_id).filter_by(source_id=key)):
            raise HTTPException(409, f"로그소스 #{key}의 정책 연결을 먼저 해제하세요.")
        row.service_id = data.service_id
    return {"updated": len(ids)}


@router.post("/sync/{kind}")
def synchronize(kind: Literal["rules", "sources"], db: DB, request: Request):
    if request.app.state.empty_profile or request.app.state.connection.mode != "mock":
        raise HTTPException(409, "Mock 동기화는 별도의 시연 DB에서 실행하세요.")
    client = request.app.state.qradar
    records = asyncio.run(client.list_rules() if kind == "rules" else client.list_sources())
    model = Rule if kind == "rules" else LogSource
    added = 0
    for item in records.rows:
        if not db.get(model, item["id"]):
            db.add(model(**item))
            added += 1
    refresh_keywords(db)
    return {"added": added}


class Condition(BaseModel):
    rule_id: ID | None = None
    rule_name: Name | None = None
    source_id: ID | None = None
    keyword: Name | None = None
    active: bool = True
    reason: Name

    @model_validator(mode="after")
    def require_condition(self):
        if not any((self.rule_id, self.rule_name, self.source_id, self.keyword)):
            raise ValueError("최소 하나의 탐지 조건이 필요합니다.")
        return self


@router.get("/exceptions")
def exceptions(db: DB):
    return db.scalars(select(ExceptionCondition).order_by(
        ExceptionCondition.rule_id.is_(None), ExceptionCondition.id)).all()


@router.post("/exceptions", status_code=201)
def add_exception(data: Condition, db: DB):
    row = ExceptionCondition(**data.model_dump())
    db.add(row)
    refresh_exclusions(db)
    return {"id": row.id}


@router.put("/exceptions/{key}")
def edit_exception(key: int, data: Condition, db: DB):
    row = require(db, ExceptionCondition, key)
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    refresh_exclusions(db)
    return {"id": key}


@router.delete("/exceptions/{key}")
def delete_exception(key: int, db: DB):
    db.delete(require(db, ExceptionCondition, key))
    refresh_exclusions(db)
    return {"id": key}


class Trial(BaseModel):
    policy: PolicyInput
    policy_id: ID | None = None
    offense_id: ID
    user_id: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    stage: Literal["identity", "logs", "summary"] = "logs"


@router.post("/aql/{operation}")
def trial(operation: Literal["preview", "test"], data: Trial, request: Request, db: DB):
    if request.app.state.empty_profile or request.app.state.connection.mode != "mock":
        raise HTTPException(409, "직접 실행은 Mock 전용입니다. Real은 연동 설정의 승인 절차를 사용하세요.")
    client = request.app.state.qradar
    raw = asyncio.run(client.get_event(data.offense_id))
    if not raw:
        raise HTTPException(404)
    event = normalize(raw)
    stored = db.get(Offense, data.offense_id)
    if stored:
        moment = stored.detected_at
        event["start_time"] = (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).isoformat()
    result = classify(db, event)
    if not result.allowed:
        raise HTTPException(409, result.reason)
    config = data.policy.model_dump()
    config["id"] = data.policy_id
    registered = set(db.scalars(select(LogSource.id).where(
        LogSource.service_id == config["service_id"], LogSource.active)))
    sources = {r["source_id"] for r in result.allowed} & set(event["source_ids"])
    if any(r["source_id"] is None for r in result.allowed):
        sources.update(event["source_ids"])
    sources &= registered
    if data.policy.source_ids:
        sources &= set(data.policy.source_ids)
    rules = [r["id"] for r in result.allowed if r["source_id"] is None or r["source_id"] in sources]
    try:
        if data.stage in ("logs", "summary"):
            return run_select(db, client, config, event, sorted(sources), rules, data, operation == "preview")
        return asyncio.run(execute(db, client, config, event, sorted(sources), rules, data.stage,
                                   data.user_id, data.start, data.end, operation == "preview", True))
    except QueryError as exc:
        # 오류 이력도 정상 커밋한다.
        return {"status": "오류", "error": str(exc), "rows": []}


@router.get("/aql-history")
def executions(db: DB, offense_id: int | None = None):
    query = select(Execution).order_by(Execution.id.desc())
    if offense_id:
        query = query.filter_by(offense_id=offense_id)
    return db.scalars(query.limit(100)).all()
