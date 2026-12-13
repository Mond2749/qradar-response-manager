import asyncio
from datetime import date, datetime, time, timedelta, timezone

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select

from ...collection import collect, identify
from ...database import DB, require
from ...qradar.mock import MockQRadarClient, SCENARIOS
from ...models import LogSource, LogRow, Offense, Rule, Subject, Decision, Execution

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
def simulate(data: Scenario, db: DB):
    if data.offense_id in SCENARIOS or db.get(Offense, data.offense_id):
        raise HTTPException(409, "이미 사용 중인 Offense ID입니다.")
    source = require(db, LogSource, data.source_id)
    client = scenario_client(data.offense_id, require(db, Rule, data.rule_id), source.id,
                             source.action, datetime.now(timezone.utc))
    asyncio.run(collect(db, client, key=data.offense_id))
    return {"id": data.offense_id, "status": db.get(Offense, data.offense_id).status}


@router.post("/offenses/collect")
def collect_mock(request: Request, db: DB, extended: bool = False):
    return asyncio.run(collect(db, request.app.state.qradar, extended))


@router.post("/offenses/{key}/run")
def run_policy(key: int, request: Request, db: DB):
    row = require(db, Offense, key)
    if row.status == "제외":
        raise HTTPException(409, "제외 대상입니다.")
    client = request.app.state.qradar
    if row.event.get("custom_action"):
        client = scenario_client(key, require(db, Rule, row.rule_id), row.event["source_ids"][0],
                                 row.event["custom_action"], row.detected_at)
    return asyncio.run(collect(db, client, key=key))


def combine(values):
    return " · ".join(dict.fromkeys(value for value in values if value))


def summary(db, offense, people):
    event = offense.event
    plans = offense.snapshot.get("plans", [offense.snapshot])
    rules = event.get("rules", [])
    fallback = db.get(Rule, offense.rule_id) if not rules and offense.rule_id else None
    return {
        "id": offense.id, "detected_at": offense.detected_at,
        "rule": combine(r["name"] for r in rules) or (fallback.name if fallback else ""),
        "rule_ids": [r["id"] for r in rules], "source_ids": event.get("source_ids", []),
        "service_id": offense.service_id, "service": combine(p.get("service") for p in plans),
        "policy_id": offense.policy_id, "policy": combine(p.get("name") for p in plans),
        "action": combine(a for p in plans for a in p.get("actions", [])),
        "explanation": combine(p.get("explanation") for p in plans),
        "status": offense.status, "reason": offense.reason, "count": len(people),
        "user_ids": list(dict.fromkeys(p["user_id"] for p in people)),
        "email_status": combine(p["status"] for p in people), "log_count": sum(p["count"] for p in people),
    }


@router.get("/offenses")
def offenses(db: DB, start: date | None = None, end: date | None = None,
             service_id: int | None = None, policy_id: int | None = None, status: str | None = None,
             offense_id: int | None = None, source_id: int | None = None, user_id: str | None = None):
    query = select(Offense).order_by(Offense.detected_at.desc())
    if start and end and start > end:
        raise HTTPException(422, "시작일이 종료일보다 늦습니다.")
    if start:
        query = query.where(Offense.detected_at >= datetime.combine(start, time.min, KST))
    if end:
        query = query.where(Offense.detected_at <= datetime.combine(end, time.max, KST))
    if offense_id:
        query = query.where(Offense.id == offense_id)
    if status:
        query = query.where(Offense.status == status)
    else:
        query = query.where(Offense.status != "제외")
    people = {}
    for subject in subject_rows(db):
        people.setdefault(subject["offense_id"], []).append(subject)
    results = []
    for row in db.scalars(query):
        plans = row.snapshot.get("plans", [row.snapshot])
        if service_id and not any(p.get("service_id") == service_id for p in plans):
            continue
        if policy_id and not any(p.get("id") == policy_id for p in plans):
            continue
        item = summary(db, row, people.get(row.id, []))
        if source_id and source_id not in item["source_ids"]:
            continue
        if user_id and not any(user_id.casefold() in uid.casefold() for uid in item["user_ids"]):
            continue
        results.append(item)
    return results


def subject_rows(db, offense_id=None):
    count = select(func.count(LogRow.id)).where(LogRow.subject_id == Subject.id).scalar_subquery()
    query = select(Subject, Offense, count).join(Offense).where(Offense.status == "수집 완료").order_by(Subject.id)
    if offense_id is not None:
        query = query.where(Subject.offense_id == offense_id)
    return [subject_summary(*row) for row in db.execute(query)]


def subject_summary(subject, offense, count):
    return {
        "id": subject.id, "offense_id": subject.offense_id, "user_id": subject.user_id,
        "user_name": subject.user_name, "email": subject.email, "status": subject.status,
        "count": count, "policy": subject.config.get("name"), "policy_id": subject.policy_id,
        "service": subject.config.get("service"), "action": combine(subject.config.get("actions", [])),
        "explanation": subject.config.get("explanation"), "detected_at": offense.detected_at,
        "eligible": bool(subject.email and subject.status == "정상" and count and offense.status == "수집 완료"),
    }


@router.get("/offenses/{key}")
def offense_detail(key: int, db: DB):
    offense = require(db, Offense, key)
    subjects = subject_rows(db, key)
    plans = offense.snapshot.get("plans", [offense.snapshot])
    logs = db.scalars(select(LogRow).filter_by(offense_id=key).order_by(LogRow.sequence)) if subjects else []
    return {
        **summary(db, offense, subjects), "subjects": subjects, "logs": [row.payload for row in logs],
        "fields": list(dict.fromkeys(f for p in plans for f in p.get("fields", []))),
        "history": db.scalars(select(Decision).filter_by(offense_id=key).order_by(Decision.id.desc())).all(),
        "executions": db.scalars(select(Execution).filter_by(offense_id=key).order_by(Execution.id.desc()).limit(50)).all(),
    }


@router.get("/subjects")
def subjects(db: DB):
    return subject_rows(db)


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
                or identify(row.payload, subject.config) != expected
                or (subject.config.get("pairs") and [row.payload.get("rule_id"), row.payload.get("logsourceid")] not in subject.config["pairs"])):
            raise HTTPException(409, "로그의 대상자 정보가 일치하지 않습니다.")
        logs.append(row.payload)
    executions = db.scalars(select(Execution).filter_by(offense_id=offense_id, policy_id=subject.policy_id)
                            .where(Execution.stage == "logs",
                                   (Execution.user_id == subject.user_id) | Execution.user_id.is_(None))
                            .order_by(Execution.id.desc()).limit(10)).all()
    return {**subject_summary(subject, offense, len(logs)), "executions": executions, "logs": logs, "fields": subject.config["fields"]}
