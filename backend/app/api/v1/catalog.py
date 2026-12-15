from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ...catalog import Name, PolicyInput, ServiceInput, policy_data, refresh_keywords, rule_data, save_policy
from ...database import DB, require
from ...models import Extraction, Offense, Policy, Rule, RuleMapping, Service, LogSource

router = APIRouter(tags=["정책 관리"])


@router.get("/services")
def services(db: DB):
    sources = db.scalars(select(LogSource)).all()
    policies = db.scalars(select(Policy)).all()
    mapped = [r["candidates"][0] for r in rule_data(db) if len(r["candidates"]) == 1]
    return [
        {"id": s.id, "name": s.name, "active": s.active,
         "description": s.description, "created_at": s.created_at, "updated_at": s.updated_at,
         "sources": [r.name for r in sources if r.service_id == s.id],
         "policy_names": [p.name for p in policies if p.service_id == s.id],
         "policies": sum(p.service_id == s.id for p in policies),
         "rules": sum(m["service_id"] == s.id for m in mapped)}
        for s in db.scalars(select(Service).order_by(Service.id))
    ]


@router.post("/services", status_code=201)
def add_service(data: ServiceInput, db: DB):
    service = Service(**data.model_dump())
    db.add(service)
    db.flush()
    return {"id": service.id}


@router.put("/services/{key}")
def update_service(key: int, data: ServiceInput, db: DB):
    service = require(db, Service, key)
    service.name, service.active = data.name, data.active
    if "description" in data.model_fields_set:
        service.description = data.description
    refresh_keywords(db)
    return {"id": key}


@router.delete("/services/{key}")
def delete_service(key: int, db: DB):
    if db.scalar(select(LogSource.id).filter_by(service_id=key)) or db.scalar(select(Policy.id).filter_by(service_id=key)) or db.scalar(
        select(Offense.id).filter_by(service_id=key)
    ):
        raise HTTPException(409, "연결된 로그소스, 정책 또는 탐지 이력이 있어 삭제할 수 없습니다.")
    db.delete(require(db, Service, key))
    return {"id": key}


def validate_query(db, data):
    from ...aql import render, QueryError
    sources = data.source_ids or list(db.scalars(select(LogSource.id).filter_by(service_id=data.service_id)))
    # A synthetic event checks query syntax only. Actual offense rules and
    # identity are still independently validated during collection.
    event = {"id":1, "start_time":"2000-01-01T00:00:00Z", "source_ip":"192.0.2.1",
             "offense_source":"demo", "rules":[{"id":rid, "source_id":None} for rid in (data.rule_ids or [])]}
    config = data.model_dump()
    if config["aggregation"].get("period_mode") == "day_kst":
        from ...aql import batch_options
        try:
            config["minutes"] = 1440 + batch_options(config["aggregation"])[1]
        except QueryError as exc:
            raise HTTPException(422,str(exc)) from None
    for stage, query in (("identity", data.identity_aql if data.identity_mode=="custom" else None),
                         ("logs", data.aql), ("summary", data.summary_aql)):
        if not query and not (stage=="identity" and data.identity_mode=="custom"):
            continue
        try:
            render(config,event,sources or [1],stage,"demo")
        except (QueryError, ValueError, KeyError) as exc:
            raise HTTPException(422, f"{stage} AQL 검증 실패 · {exc}") from None


@router.post("/policies/validate")
def validate_policy(data:PolicyInput, db:DB, key:int|None=None):
    # 저장과 동일한 매핑·필드·AQL 검증을 실행하고 운영 테이블에는 반영하지 않는다.
    validate_query(db,data)
    transaction = db.begin_nested()
    try:
        save_policy(db, require(db,Policy,key) if key else Policy(), data)
        db.flush()
    finally:
        transaction.rollback()
    return {"state":"검증 완료"}


@router.get("/policies")
def policies(db: DB):
    return [policy_data(p, e) for p, e in db.execute(select(Policy, Extraction).join(Extraction).order_by(Policy.id))]


@router.post("/policies", status_code=201)
def add_policy(data: PolicyInput, db: DB):
    if data.active:
        validate_query(db,data)
    policy = Policy()
    save_policy(db, policy, data)
    return {"id": policy.id}


@router.put("/policies/{key}")
def update_policy(key: int, data: PolicyInput, db: DB):
    from ...models import Control
    from .progress import current_actor
    from datetime import datetime, timezone
    record = db.get(Control, f"policy:{key}") or Control(key=f"policy:{key}",data={})
    policy = require(db, Policy, key)
    previous = policy_data(policy,db.get(Extraction,key))
    if data.active:
        validate_query(db,data)
    save_policy(db, policy, data)
    record.data = {"versions":[*record.data.get("versions",[]),{"before":previous,"after":data.model_dump(),
                   "actor":current_actor(),"time":datetime.now(timezone.utc).isoformat()}]}
    db.add(record)
    return {"id": key}


@router.delete("/policies/{key}")
def delete_policy(key: int, db: DB):
    policy = require(db, Policy, key)
    if db.scalar(select(Offense.id).filter_by(policy_id=key)) or db.scalar(
        select(RuleMapping.rule_id).filter_by(policy_id=key, source="manual")
    ):
        raise HTTPException(409, "직접 매핑된 룰 또는 처리 이력이 있습니다. 비활성화를 사용하세요.")
    db.execute(delete(RuleMapping).where(RuleMapping.policy_id == key))
    db.delete(policy)
    return {"id": key}


class RuleInput(BaseModel):
    id: int = Field(gt=0, le=2147483647)
    name: Name
    description: str = ''
    rule_type: Name = 'custom'
    active: bool = True


class MappingInput(BaseModel):
    policy_id: int | None


@router.get("/rules")
def rules(db: DB):
    return rule_data(db)


@router.post("/rules", status_code=201)
def add_rule(data: RuleInput, db: DB):
    db.add(Rule(**data.model_dump()))
    refresh_keywords(db)
    return {"id": data.id}


@router.put("/rules/{key}/mapping")
def map_rule(key: int, data: MappingInput, db: DB):
    require(db, Rule, key)
    db.execute(delete(RuleMapping).where(RuleMapping.rule_id == key))
    if data.policy_id is not None:
        policy = require(db, Policy, data.policy_id)
        if not policy.active or not db.get(Service, policy.service_id).active:
            raise HTTPException(409, "비활성 시스템 또는 정책에는 매핑할 수 없습니다.")
        db.add(RuleMapping(rule_id=key, policy_id=policy.id, source="manual"))
    refresh_keywords(db)
    return {"id": key}


@router.put("/rules/{key}")
def edit_rule(key: int, data: RuleInput, db: DB):
    row = require(db, Rule, key)
    if key != data.id:
        raise HTTPException(422, "룰 ID는 변경할 수 없습니다.")
    for name, value in data.model_dump().items():
        setattr(row, name, value)
    refresh_keywords(db)
    return {"id": key}


@router.delete("/rules/{key}")
def delete_rule(key: int, db: DB):
    from ...models import ExceptionCondition
    row = require(db, Rule, key)
    if (db.scalar(select(RuleMapping.policy_id).filter_by(rule_id=key)) is not None
            or db.scalar(select(ExceptionCondition.id).filter_by(rule_id=key)) is not None
            or any(o.rule_id == key or any(r.get("id") == key for r in (o.event or {}).get("rules", []))
                   for o in db.scalars(select(Offense)))):
        raise HTTPException(409, "룰 매핑·예외·탐지 이력이 존재합니다. 비활성화를 사용하세요.")
    db.delete(row)
    return {"id": key}
