from ...aql import row_scope, VERIFIED_SCOPE, scope_matches_plan
import asyncio
from datetime import date, datetime, time, timedelta, timezone

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import String, cast, func, or_, select

from ...catalog import Name
from ...classification import by_description, classify
from ...collection import collect, identify
from ...database import DB, require
from ...qradar.mock import MockQRadarClient, SCENARIOS
from ...models import (
    PROGRESS_STATES, CollectionRunItem, Service, Policy, LogSource, LogRow, Offense, Rule, Subject, Decision, Execution, ProgressHistory,
)

router = APIRouter(tags=["탐지 및 소명 대상자"])
KST = timezone(timedelta(hours=9))


class Scenario(BaseModel):
    offense_id: int = Field(gt=0, le=2147483647)
    rule_id: int = Field(gt=0)
    source_id: int = Field(gt=0)


def scenario_client(key, rule, source, action, moment):
    return MockQRadarClient(scenario={
        "id": key, "description": rule.name, "rule_id": rule.id, "action": action,
        "rules": [{"id": rule.id, "name": rule.name, "source_id": source}],
        "log_sources": [{"id": source}], "start_time": moment.isoformat(),
        "offense_source": "demo-a", "offense_type": "mock_user", "source_ip": "192.0.2.10",
    })


@router.post("/offenses/scenario")
def simulate(data: Scenario, db: DB, request: Request):
    if request.app.state.empty_profile or request.app.state.connection.mode != "mock":
        raise HTTPException(409, "가상 탐지는 Mock 시연 DB에서만 생성할 수 있습니다.")
    if data.offense_id in SCENARIOS or db.get(Offense, data.offense_id):
        raise HTTPException(409, "이미 사용 중인 Offense ID입니다.")
    source = require(db, LogSource, data.source_id)
    client = scenario_client(data.offense_id, require(db, Rule, data.rule_id), source.id,
                             source.action, datetime.now(timezone.utc))
    asyncio.run(collect(db, client, key=data.offense_id))
    return {"id": data.offense_id, "status": db.get(Offense, data.offense_id).status}


@router.post("/offenses/collect")
def collect_mock(request: Request, db: DB, extended: bool = False):
    if request.app.state.empty_profile:
        raise HTTPException(409, "Mock 수집은 별도의 시연 DB에서 실행하세요.")
    if request.app.state.connection.mode!="mock":
        raise HTTPException(409,"Real 환경에서는 Mock 수집을 실행할 수 없습니다.")
    if db.scalar(select(Offense.id).where(Offense.id.in_(SCENARIOS), Offense.origin != "mock")):
        raise HTTPException(409, "다른 QRadar 환경의 Offense가 있습니다. 시연 DB를 분리하세요.")
    return asyncio.run(collect(db, request.app.state.qradar, extended))


@router.post("/offenses/{key}/run")
def run_policy(key: int, request: Request, db: DB):
    row = require(db, Offense, key)
    if row.origin != "mock" or request.app.state.connection.mode != "mock":
        raise HTTPException(409, "QRadar 수동 수집에서 다시 미리보기 후 승인하세요.")
    if row.status == "제외":
        raise HTTPException(409, "제외 대상입니다.")
    client = request.app.state.qradar
    if row.event.get("custom_action"):
        client = scenario_client(key, require(db, Rule, row.rule_id), row.event["source_ids"][0],
                                 row.event["custom_action"], row.detected_at)
    return asyncio.run(collect(db, client, key=key, selected_events=[row.raw_json]))


class MappingTest(BaseModel):
    source_ids: list[int] = Field(min_length=1, max_length=100)
    description: str = Field(max_length=4096)


@router.post("/offenses/mapping-test")
def mapping_test(data: MappingTest, db: DB):
    from ...classification import source_only_conditions
    from ...models import ExceptionCondition
    ignored = source_only_conditions(db.scalars(select(ExceptionCondition).filter_by(active=True)).all())
    ids = [sid for sid in data.source_ids if sid not in ignored]
    if not ids:
        return {"status":"제외","reason":"명시적 제외 로그소스만 포함","service":None,"policy":None}
    result = by_description(db, {**data.model_dump(), "source_ids":ids, "rules": []}, [], test=True)
    service = db.get(Service, result.service_id) if result.service_id else None
    return {"status": result.state, "reason": result.reason, "service": service.name if service else None,
            "policy": result.plans[0]["name"] if result.plans else None}


class Assignment(BaseModel):
    policy_id: int | None = Field(gt=0)
    reason: Name
    confirmed: bool = Field(strict=True)


@router.post("/offenses/{key}/classification")
def assign_policy(key: int, data: Assignment, db: DB):
    row = require(db, Offense, key)
    if not data.confirmed or not row.event or row.status == "제외":
        raise HTTPException(409, "분류 가능한 탐지 건과 관리자 확인이 필요합니다.")
    if any(r.review or r.review_parent or r.progress!="소명 대기"
           for r in db.scalars(select(Subject).filter_by(offense_id=key))):
        raise HTTPException(409, "검토 또는 발송 이력이 있는 탐지는 재분류할 수 없습니다.")
    before = f"{row.service_id or '-'}/{row.policy_id or '-'}"
    if data.policy_id:
        policy = require(db, Policy, data.policy_id)
        system = require(db, Service, policy.service_id)
        if not policy.active or not system.active:
            raise HTTPException(409, "활성 시스템과 정책을 선택하세요.")
        plans = [{"id": policy.id, "name": policy.name, "service_id": system.id, "service": system.name}]
        service_id = system.id
    else:
        result = classify(db, row.event)
        plans = result.plans
        service_id = plans[0]["service_id"] if len(plans) == 1 else result.service_id
    row.manual_policy_id = data.policy_id
    row.policy_id = plans[0]["id"] if len(plans) == 1 else None
    row.service_id = service_id
    # Keep original subject snapshots and logs. Require a new validation before exposing them.
    row.snapshot = {**row.snapshot, "classification": plans}
    row.status = "재검토"
    mode = "수동 분류" if data.policy_id else "자동 재분류"
    row.reason = f"로컬 담당자 · {mode} {before} → {service_id or '-'}/{row.policy_id or '-'} · {data.reason}"
    db.add(Decision(offense_id=key, status=row.status, reason=row.reason))
    return {"id": key, "status": row.status, "policy_id": row.policy_id}


def display_plans(offense):
    return offense.snapshot.get("classification", offense.snapshot.get("plans", [offense.snapshot]))


def combine(values):
    return " · ".join(dict.fromkeys(value for value in values if value))


def summary(db, offense, people):
    event = offense.event
    plans = display_plans(offense)
    rules = event.get("rules", [])
    fallback = db.get(Rule, offense.rule_id) if not rules and offense.rule_id else None
    service = db.get(Service, offense.service_id) if offense.service_id else None
    return {
        "description": offense.description, "offense_type": offense.offense_type, "qradar_status": offense.qradar_status,
        "id": offense.id, "detected_at": (offense.detected_at if offense.detected_at.tzinfo
                                            else offense.detected_at.replace(tzinfo=timezone.utc)),
        "rule": combine(r["name"] for r in rules) or (fallback.name if fallback else ""),
        "rule_ids": [r["id"] for r in rules], "source_ids": event.get("source_ids", []),
        "service_id": offense.service_id, "service": combine(p.get("service") for p in plans) or (service.name if service else ""),
        "policy_id": offense.policy_id, "policy": combine(p.get("name") for p in plans),
        "action": combine(a for p in plans for a in p.get("actions", [])),
        "explanation": combine(p.get("explanation") for p in plans),
        "status": offense.status, "reason": offense.reason, "count": len(people),
        "user_ids": list(dict.fromkeys(p["user_id"] for p in people)),
        "email_status": combine(p["status"] for p in people), "log_count": sum(p["count"] for p in people),
        "detected_count": sum(p["count"] for p in people),
        "scope_comparison": [p["scope_stats"] for p in people if p.get("scope_stats")],
    }


@router.get("/offenses")
def offenses(db: DB, description: str = "", offense_type: str = "",
             offense_source: str = "", qradar_status: str = "", page: int | None = None, size: int = 25, start: date | None = None, end: date | None = None,
             service_id: int | None = None, policy_id: int | None = None, status: str | None = None,
             offense_id: int | None = None, source_id: int | None = None, user_id: str | None = None):
    if (page is not None and page < 1) or not 1 <= size <= 100:
        raise HTTPException(422, "페이지와 조회 건수를 확인하세요.")
    query = select(Offense).order_by(Offense.detected_at.desc(), Offense.id)
    for column, value in [(Offense.description, description), (Offense.offense_source, offense_source)]:
        if value.strip():
            query = query.where(column.icontains(value.strip(), autoescape=True))
    for column, value in [(Offense.offense_type, offense_type), (Offense.qradar_status, qradar_status)]:
        if value.strip():
            query = query.where(func.lower(column) == value.strip().lower())
    if start and end and start > end:
        raise HTTPException(422, "시작일이 종료일보다 늦습니다.")
    if start:
        query = query.where(Offense.detected_at >= datetime.combine(start, time.min, KST).astimezone(timezone.utc))
    if end:
        query = query.where(Offense.detected_at <= datetime.combine(end, time.max, KST).astimezone(timezone.utc))
    if offense_id:
        query = query.where(Offense.id == offense_id)
    if status=="미분류 전체":
        from .collection import UNCLASSIFIED
        query = query.where(Offense.status.in_(UNCLASSIFIED))
    elif status:
        query = query.where(Offense.status == status)
    else:
        query = query.where(Offense.status != "제외")
    people = {}
    for subject in subject_rows(db):
        people.setdefault(subject["offense_id"], []).append(subject)
    results = []
    for row in db.scalars(query):
        plans = display_plans(row)
        if service_id and row.service_id != service_id and not any(p.get("service_id") == service_id for p in plans):
            continue
        if policy_id and not any(p.get("id") == policy_id for p in plans):
            continue
        item = summary(db, row, people.get(row.id, []))
        if source_id and source_id not in item["source_ids"]:
            continue
        if user_id and not any(user_id.casefold() in uid.casefold() for uid in item["user_ids"]):
            continue
        results.append(item)
    if page is not None:
        return {"total": len(results), "rows": results[(page - 1) * size:page * size]}
    return results


def subject_rows(db, offense_id=None, *, progress=None, service_id=None, policy_id=None,
                 start=None, end=None, q="", date_by="detected_at", sort="detected_at",
                 direction="desc"):
    count = select(func.count(LogRow.id)).where(LogRow.subject_id == Subject.id).scalar_subquery()
    system = func.coalesce(Subject.config["service_id"].as_integer(), Policy.service_id)
    completed = select(func.max(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == Subject.id, ProgressHistory.current == "소명 완료"
    ).scalar_subquery()
    first_completed = select(func.min(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == Subject.id, ProgressHistory.current == "소명 완료"
    ).scalar_subquery()
    last_status_change = select(func.max(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == Subject.id, ProgressHistory.previous != ProgressHistory.current
    ).scalar_subquery()
    latest_completed = func.coalesce(completed, Subject.completed_at)
    date_columns = {
        "detected_at": Offense.detected_at,
        "requested_at": Subject.requested_at,
        "completed_at": latest_completed,
        "status_changed_at": last_status_change,
    }
    if date_by not in date_columns:
        raise HTTPException(422, "날짜 기준을 확인하세요.")
    sort_columns = {
        **date_columns,
        "offense_id": Subject.offense_id,
        "user_id": Subject.user_id,
        "user_name": Subject.user_name,
        "progress": Subject.progress,
        "policy": Policy.name,
    }
    if sort not in sort_columns or direction not in ("asc", "desc"):
        raise HTTPException(422, "정렬 기준을 확인하세요.")
    collected = select(CollectionRunItem.id).where(CollectionRunItem.offense_id == Offense.id).exists()
    query = (select(Subject, Offense, count, system, collected,
                    func.coalesce(first_completed, Subject.completed_at),
                    latest_completed, last_status_change)
             .select_from(Subject).join(Offense).join(Policy, Subject.policy_id == Policy.id)
             .where(Offense.status == "수집 완료"))
    if progress == "미완료":
        query = query.where(Subject.progress.not_in(("소명 완료", "소명 제외")))
    elif progress:
        if progress not in PROGRESS_STATES:
            raise HTTPException(422, "소명 상태를 확인하세요.")
        query = query.where(Subject.progress == progress)
    if q.strip():
        term = q.strip().removeprefix("#")
        query = query.where(or_(*(col.icontains(term, autoescape=True) for col in (
            cast(Subject.offense_id, String), Subject.user_id, Subject.user_name, Subject.email,
            Subject.progress, Subject.status, Policy.name))))
    if service_id is not None:
        query = query.where(system == service_id)
    if policy_id is not None:
        query = query.where(Subject.policy_id == policy_id)
    if start and end and start > end:
        raise HTTPException(422, "시작일이 종료일보다 늦습니다.")
    if start:
        query = query.where(date_columns[date_by] >= datetime.combine(start, time.min, KST).astimezone(timezone.utc))
    if end:
        query = query.where(date_columns[date_by] < datetime.combine(
            end + timedelta(days=1), time.min, KST
        ).astimezone(timezone.utc))
    if offense_id is not None:
        query = query.where(Subject.offense_id == offense_id)
    order_column = sort_columns[sort]
    query = query.order_by(
        (order_column.asc() if direction == "asc" else order_column.desc()).nulls_last(),
        Subject.id.asc(),
    )
    return [
        subject_summary(
            subject, offense, row_count, system_id, collected=collected,
            first_completed_at=first_completed_at,
            last_completed_at=last_completed_at,
            last_status_changed_at=status_changed_at,
        )
        for subject, offense, row_count, system_id, collected, first_completed_at, last_completed_at, status_changed_at
        in db.execute(query)
    ]


def subject_summary(subject, offense, count, service_id=None, *, collected=False, first_completed_at=None,
                    last_completed_at=None, last_status_changed_at=None):
    return {
        "id": subject.id, "offense_id": subject.offense_id, "user_id": subject.user_id,
        "progress": subject.progress, "progress_version": subject.progress_version,
        "review_id": subject.review_parent or subject.id,
        "managed": bool(collected or subject.review or subject.review_parent or offense.origin != "mock"),
        "completed_at": subject.completed_at, "requested_at": subject.requested_at,
        "first_completed_at": first_completed_at, "last_completed_at": last_completed_at,
        "last_status_changed_at": last_status_changed_at,
        "service_id": service_id or subject.config.get("service_id"),
        "user_name": subject.user_name, "email": subject.email, "status": subject.status,
        "count": count, "detected_count": count, "scope_stats": subject.config.get("scope_stats"),
        "policy": subject.config.get("name"), "policy_id": subject.policy_id,
        "service": subject.config.get("service"), "action": combine(subject.config.get("actions", [])),
        "explanation": subject.config.get("explanation"), "detected_at": offense.detected_at,
        "eligible": bool(subject.email and subject.status == "정상" and count and offense.status == "수집 완료"),
    }


def progress_dates(db, subject):
    first_completed = db.scalar(select(func.min(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == subject.id, ProgressHistory.current == "소명 완료"
    ))
    last_completed = db.scalar(select(func.max(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == subject.id, ProgressHistory.current == "소명 완료"
    ))
    last_status_changed = db.scalar(select(func.max(ProgressHistory.changed_at)).where(
        ProgressHistory.subject_id == subject.id, ProgressHistory.previous != ProgressHistory.current
    ))
    if first_completed is None:
        first_completed = subject.completed_at
    if last_completed is None:
        last_completed = subject.completed_at
    return first_completed, last_completed, last_status_changed


@router.get("/offenses/{key}")
def offense_detail(key: int, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    offense = require(db, Offense, key)
    subjects = subject_rows(db, key)
    plans = offense.snapshot.get("plans", [offense.snapshot])
    logs = db.scalars(select(LogRow).filter_by(offense_id=key).order_by(LogRow.sequence)) if subjects else []
    return {
        "raw_json": offense.raw_json, "manual_policy_id": offense.manual_policy_id,
        "origin": "mock" if offense.origin == "mock" else "real" if offense.origin else None,
        **summary(db, offense, subjects), "subjects": subjects, "logs": [{k:v for k,v in row.payload.items() if k != VERIFIED_SCOPE} for row in logs],
        "fields": list(dict.fromkeys(f for p in plans for f in p.get("fields", []))),
        "history": db.scalars(select(Decision).filter_by(offense_id=key).order_by(Decision.id.desc())).all(),
        "executions": db.scalars(select(Execution).filter_by(offense_id=key).order_by(Execution.id.desc()).limit(50)).all(),
    }


@router.get("/subjects")
def subjects(db: DB, progress: str | None = None, q: str = "", service_id: int | None = None,
             policy_id: int | None = None, start: date | None = None, end: date | None = None,
             date_by: str = "detected_at", sort: str = "detected_at", direction: str = "desc"):
    return subject_rows(
        db, progress=progress, q=q, service_id=service_id, policy_id=policy_id,
        start=start, end=end, date_by=date_by, sort=sort, direction=direction,
    )


@router.get("/offenses/{offense_id}/subjects/{key}")
def subject_detail(offense_id: int, key: int, db: DB):
    subject = require(db, Subject, key)
    if subject.offense_id != offense_id:
        raise HTTPException(404)
    offense = require(db, Offense, offense_id)
    if offense.status != "수집 완료":
        raise HTTPException(409, "현재 소명 처리 대상이 아닙니다.")
    logs = []
    for row in db.scalars(select(LogRow).filter_by(subject_id=key).order_by(LogRow.sequence)):
        expected = (subject.user_id, subject.user_name)
        if (row.offense_id != offense_id or (row.user_id, row.user_name) != expected
                or row_scope(row.payload).get("offense_id", offense_id) != offense_id
                or row_scope(row.payload).get("policy_id", subject.policy_id) != subject.policy_id
                or row_scope(row.payload).get("service_id", subject.config.get("service_id")) != subject.config.get("service_id")
                or identify(row.payload, subject.config) != expected
                or (subject.config.get("pairs") and not scope_matches_plan(row.payload,subject.config))):
            raise HTTPException(409, "로그의 대상자 정보가 일치하지 않습니다.")
        logs.append({k:v for k,v in row.payload.items() if k != VERIFIED_SCOPE})
    executions = db.scalars(select(Execution).filter_by(offense_id=offense_id, policy_id=subject.policy_id)
                            .where(Execution.stage == "logs",
                                   (Execution.user_id == subject.user_id) | Execution.user_id.is_(None))
                            .order_by(Execution.id.desc()).limit(10)).all()
    first_completed, last_completed, last_status_changed = progress_dates(db, subject)
    collected = db.scalar(select(CollectionRunItem.id).filter_by(offense_id=offense_id).limit(1))
    return {**subject_summary(subject, offense, len(logs), collected=collected), "executions": executions,
            "first_completed_at": first_completed, "last_completed_at": last_completed,
            "last_status_changed_at": last_status_changed,
            "review_comment": subject.review_comment, "response_text": subject.response_text,
            "exclusion_reason": subject.exclusion_reason, "logs": logs, "fields": subject.config["fields"]}
