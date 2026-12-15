from collections import defaultdict
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import Extraction, Policy, Rule, RuleMapping, Service, PolicySource, LogSource

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


class ServiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    active: bool = True
    description: str = Field("", max_length=2000)


class PolicyInput(ServiceInput):
    service_id: int
    explanation: str = Field("", max_length=500)
    summary_template: Name | None = None
    source_ids: list[int] = Field(default_factory=list)
    rule_ids: list[int] | None = None
    identity_mode: Literal["events", "field", "custom"] = "events"
    offense_field: Name = "offense_source"
    identity_aql: str = Field("", max_length=10000)
    query_mode: Literal["offense", "user", "custom", "policy_user"] = "offense"
    minutes: int = Field(60, ge=1, le=10080)
    max_rows: int = Field(500, ge=1, le=10000)
    timeout: int = Field(15, ge=1, le=120)
    severity: Literal["낮음", "중간", "높음", "긴급"] = "중간"
    description_keywords: list[Name] = Field(default_factory=list, max_length=50)
    exclude_keywords: list[Name] = Field(default_factory=list, max_length=50)
    keyword_mode: Literal["contains", "exact"] = "contains"
    keyword_logic: Literal["AND", "OR"] = "OR"
    deadline_days: int = Field(0,ge=0,le=3650)
    summary_aql: str = Field("", max_length=10000)
    summary_fields: list[Name] = Field(default_factory=list, max_length=100)
    keywords: list[Name] = Field(default_factory=list, max_length=50)
    mail_template: Name | None = None
    excel_template: Name | None = None
    aql: str = Field("", max_length=10000)
    fields: list[Name] = Field(default_factory=lambda: ["marker", "action"], max_length=100)
    user_id_field: Name = "user_id"
    user_name_field: Name = "user_name"
    field_mapping: dict[Name, Name] = Field(default_factory=dict, max_length=40)
    aggregation: dict = Field(default_factory=dict)


def policy_data(policy: Policy, extraction: Extraction):
    db = Session.object_session(policy)
    sources = db.scalars(select(PolicySource.source_id).filter_by(policy_id=policy.id)).all()
    rules = db.scalars(select(RuleMapping.rule_id).filter_by(policy_id=policy.id, source="manual")).all()
    return {"id": policy.id, "source_ids": sorted(sources), "rule_ids": sorted(rules), **{
        name: getattr(extraction if name in Extraction.__table__.columns else policy, name)
        for name in PolicyInput.model_fields if name not in {'source_ids', 'rule_ids'}
    }}


def save_policy(db, policy, data):
    period = data.aggregation.get("period_mode", "rolling")
    if period not in ("rolling", "day_kst"):
        raise HTTPException(422, "조회 기간 방식을 확인하세요.")
    if period == "day_kst":
        if data.query_mode != "policy_user":
            raise HTTPException(422, "당일 조회는 사용자·정책 전체 조회 방식에서 사용하세요.")
        from .aql import batch_options, QueryError
        try:
            data = data.model_copy(update={"minutes": 1440 + batch_options(data.aggregation)[1]})
        except QueryError as exc:
            raise HTTPException(422,str(exc)) from None
    dedicated = data.aggregation.get("dedicated_source_ids", [])
    if (not isinstance(dedicated, list) or any(type(sid) is not int or sid <= 0 for sid in dedicated)
            or len(set(dedicated)) != len(dedicated)):
        raise HTTPException(422, "업무 전용 로그소스 ID는 중복 없는 양의 정수 목록이어야 합니다.")
    if dedicated and (data.query_mode != "policy_user" or set(dedicated) != set(data.source_ids)):
        raise HTTPException(422, "업무 전용 로그소스 ID와 정책에 선택한 로그소스 전체가 일치해야 합니다.")
    if data.query_mode == "policy_user":
        from .aql import QueryError, policy_filters, render
        try:
            config = data.model_dump()
            policy_filters(config)
            if data.offense_field != "offense_source":
                raise QueryError("정책 전체 조회는 Offense Source 식별 필드를 사용하세요.")
            event={"id":1,"start_time":"2026-01-01T00:00:00+00:00","offense_source":"qrm-test",
                   "rules":[]}
            render(config,event,data.source_ids,"logs")
        except QueryError as exc:
            raise HTTPException(422,str(exc)) from None
    for name in ("raw_schema","summary_schema"):
        specs=data.aggregation.get(name,[])
        if not isinstance(specs,list) or len(specs)>100:
            raise HTTPException(422,"필드 설정 배열을 확인하세요.")
        labels=set()
        for spec in specs:
            if (not isinstance(spec,dict) or not isinstance(spec.get("key"),str) or not spec["key"]
                    or spec.get("format","text") not in ("text","number","kst")
                    or not isinstance(spec.get("required",False),bool)):
                raise HTTPException(422,"필드명과 형식을 확인하세요.")
            label=spec.get("label",spec["key"])
            if not isinstance(label,str) or not label or label=="Offense" or label in labels:
                raise HTTPException(422,"표시 이름의 공백 또는 중복을 확인하세요.")
            labels.add(label)
    if data.user_id_field == data.user_name_field:
        raise HTTPException(422, "사용자 ID와 이름 필드를 구분하세요.")
    if not db.get(Service, data.service_id):
        raise HTTPException(422, "서비스를 선택하세요.")
    extraction = db.get(Extraction, policy.id) if policy.id else Extraction()
    for name, value in data.model_dump(exclude={"source_ids", "rule_ids"}).items():
        setattr(extraction if name in Extraction.__table__.columns else policy, name, value)
    db.add(policy)
    db.flush()
    extraction.policy_id = policy.id
    db.add(extraction)
    db.execute(delete(PolicySource).where(PolicySource.policy_id == policy.id))
    for sid in set(data.source_ids):
        source = db.get(LogSource, sid)
        if not source or source.service_id != data.service_id:
            raise HTTPException(422, "같은 시스템에 연결된 로그소스만 선택하세요.")
        db.add(PolicySource(policy_id=policy.id, source_id=sid))
    if data.rule_ids is not None:
        db.execute(delete(RuleMapping).where(RuleMapping.policy_id == policy.id, RuleMapping.source == "manual"))
        for rid in set(data.rule_ids):
            if not db.get(Rule, rid):
                raise HTTPException(422, "등록된 룰을 선택하세요.")
            if db.scalar(select(RuleMapping.policy_id).filter_by(rule_id=rid, source="manual")):
                raise HTTPException(409, "다른 정책에 직접 지정한 룰입니다. 룰 매핑에서 변경하세요.")
            db.execute(delete(RuleMapping).where(RuleMapping.rule_id == rid))
            db.add(RuleMapping(rule_id=rid, policy_id=policy.id, source="manual"))
    refresh_keywords(db)


def refresh_keywords(db: Session):
    db.flush()
    db.execute(delete(RuleMapping).where(RuleMapping.source == "keyword"))
    manual = set(db.scalars(select(RuleMapping.rule_id)))
    policies = db.scalars(select(Policy).join(Service).where(Service.active, Policy.active)).all()
    for rule in db.scalars(select(Rule)):
        if rule.id in manual:
            continue
        for policy in policies:
            if any(word.casefold() in rule.name.casefold() for word in policy.keywords):
                db.add(RuleMapping(rule_id=rule.id, policy_id=policy.id, source="keyword"))
    db.flush()


def rule_data(db: Session):
    candidates = defaultdict(list)
    for link, policy, service in db.execute(
        select(RuleMapping, Policy, Service).join(Policy, RuleMapping.policy_id == Policy.id)
        .join(Service, Policy.service_id == Service.id).order_by(Policy.id)
    ):
        candidates[link.rule_id].append({
            "policy_id": policy.id, "service_id": service.id, "name": policy.name,
            "service": service.name, "source": link.source, "enabled": policy.active and service.active,
        })
    result = []
    for rule in db.scalars(select(Rule).order_by(Rule.id)):
        links = candidates[rule.id]
        if not rule.active:
            state = "비활성"
        elif not links:
            state = "미매핑"
        elif len(links) > 1:
            state = "검토 필요"
        elif not links[0]["enabled"]:
            state = "비활성"
        else:
            state = "직접 매핑" if links[0]["source"] == "manual" else "자동 매핑"
        result.append({"id": rule.id, "name": rule.name, "state": state, "active": rule.active,
                       "rule_type": rule.rule_type, "description": rule.description, "candidates": links})
    return result
