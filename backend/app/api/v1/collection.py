import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi.responses import JSONResponse
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ... import diagnostics as log
from ...aql import QueryError
from ...classification import classify, normalize
from ...collection import collect, origin
from ...database import DB, require
from ...models import (
    CollectionPreview, CollectionRun, CollectionRunItem, LogRetentionPolicy, Offense, Rule,
)
from ...qradar import create_client
from ...qradar.live import RemoteError
from ...qradar.options import Options

router = APIRouter(prefix="/collection", tags=["수동 QRadar 수집"])
UTC = timezone.utc
COUNT_KEYS = ("success", "failed", "duplicate", "excluded", "unclassified")
UNCLASSIFIED = {"미분류", "미매핑", "검토 필요", "재검토", "비활성"}


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: datetime
    end: datetime
    description: str = Field("", max_length=500)
    offense_type: str = Field("", max_length=150)
    offense_source: str = Field("", max_length=500)
    qradar_status: str = Field("", max_length=100)
    source_id: int | None = Field(None, gt=0, le=2147483647)
    offset: int = Field(0, ge=0, le=2147483647)
    limit: int = Field(10, ge=1, le=100)
    offense_id: int | None = Field(None, gt=0, le=2147483647)

    @model_validator(mode="after")
    def valid_range(self):
        if not self.start.tzinfo or not self.end.tzinfo:
            raise ValueError("조회 시작과 종료에 시간대가 필요합니다.")
        if self.end <= self.start:
            raise ValueError("조회 종료는 시작보다 늦어야 합니다.")
        return self


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    offense_ids: list[int] = Field(min_length=1, max_length=100)
    confirmed: Literal[True]

    @model_validator(mode="after")
    def unique_ids(self):
        if len(set(self.offense_ids)) != len(self.offense_ids):
            raise ValueError("Offense ID를 중복 선택할 수 없습니다.")
        if any(not 0 < offense_id <= 2147483647 for offense_id in self.offense_ids):
            raise ValueError("Offense ID 형식 오류")
        return self


class RetentionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retention_days: int | None = Field(None, ge=1, le=36500)


def timestamp(value):
    parsed = value if value.tzinfo else value.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def public_item(item):
    return {
        "offense_id": item.offense_id,
        "status": item.status,
        "reason": item.reason,
        "trace_id": item.trace_id,
        "created_at": item.created_at,
    }


def public_run(db, run):
    items = db.scalars(
        select(CollectionRunItem).filter_by(run_id=run.id).order_by(CollectionRunItem.offense_id)
    ).all()
    return {
        "id": run.id,
        "mode": run.mode,
        "status": run.status,
        "scope": run.scope,
        "counts": run.counts,
        "trace_id": run.trace_id,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "reason": run.reason,
        "items": [public_item(item) for item in items],
    }


def update_item(engine, run_id, offense_id, status, reason, trace_id):
    with Session(engine) as db:
        item = db.scalar(select(CollectionRunItem).filter_by(run_id=run_id, offense_id=offense_id))
        if item:
            item.status, item.reason = status, reason
        else:
            item = CollectionRunItem(run_id=run_id, offense_id=offense_id, status=status,
                                     reason=reason, trace_id=trace_id)
            db.add(item)
        run = db.get(CollectionRun, run_id)
        counts = dict(run.counts or {key: 0 for key in COUNT_KEYS})
        counts[status] = counts.get(status, 0) + 1
        run.counts = counts
        db.commit()


def fail_run(engine, run_id, trace_id, reason):
    with Session(engine) as db:
        run = db.get(CollectionRun, run_id)
        if run and run.status in ("pending", "running"):
            run.status = "failed"
            run.reason = reason
            run.completed_at = datetime.now(UTC)
            db.commit()
    log.event("collection", "FAILED", "ERROR", trace_id=trace_id)


def preview_failure(options, client, detail, status_code):
    trace_id = log.TRACE.get() or log.new_id()
    log.event("collection", "PREVIEW", "ERROR", mode=options.mode,
              status=getattr(client, "http_status", None))
    return JSONResponse(
        {"detail": f"{detail} · Trace ID {trace_id}"},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def matches_filters(raw, event, data):
    return (data.description.strip().casefold() in event["description"].casefold()
            and data.offense_source.strip().casefold() in str(event.get("offense_source") or "").casefold()
            and (not data.offense_type or data.offense_type.strip().casefold() == str(event["offense_type"]).casefold())
            and (not data.qradar_status or data.qradar_status.strip().casefold() == str(raw.get("status")).casefold())
            and (not data.source_id or data.source_id in event["source_ids"]))


def preview_record(db, event, raw, options, *, result=None):
    stored = db.get(Offense, event["id"])
    manual = stored.manual_policy_id if stored else None
    result = result or classify(db, event, manual)
    scope = [event, raw.get("status"), result.plans, manual, options.model_dump()]
    digest = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    return {
        "id": event["id"], "detected_at": event["start_time"],
        "rule_ids": [rule["id"] for rule in event["rules"]],
        "rules": [rule["name"] for rule in event["rules"]],
        "source_ids": event["source_ids"], "classification": result.state,
        "mapping": " · ".join(f'{p["service"]} / {p["name"]}' for p in result.plans),
        "reason": result.reason, "fingerprint": digest,
    }


async def process_run(engine, run_id, options, transport, ariel_lock, mock_client):
    trace_id = ""
    with Session(engine) as db:
        run = db.get(CollectionRun, run_id)
        if not run:
            return
        trace_id = run.trace_id
        run.status = "running"
        run.started_at = datetime.now(UTC)
        db.commit()

    client = mock_client if options.mode == "mock" else create_client(
        options.mode, connection=options, demo=True, transport=transport
    )
    with ariel_lock:
        with Session(engine) as db:
            run = db.get(CollectionRun, run_id)
            offense_ids = list(run.scope["offense_ids"])
        for offense_id in offense_ids:
            try:
                raw = await client.get_event(offense_id)
                if raw is None:
                    raise RemoteError("선택한 Offense를 다시 조회할 수 없습니다.")
                with Session(engine) as db:
                    if engine.dialect.name == "postgresql":
                        db.connection().exec_driver_sql("SELECT pg_advisory_xact_lock(710301)")
                    names = {row.id: row.name for row in db.scalars(select(Rule))}
                    event = normalize(raw, names, allow_mock_default=options.mode == "mock")
                    run = db.get(CollectionRun, run_id)
                    expected = next(record for record in run.scope["records"] if record["id"] == offense_id)
                    start = datetime.fromisoformat(run.scope["start"])
                    end = datetime.fromisoformat(run.scope["end"])
                    detected_at = timestamp(datetime.fromisoformat(event["start_time"]))
                    existing = db.get(Offense, offense_id)
                    result = classify(db, event, existing.manual_policy_id if existing else None)
                    current = preview_record(db, event, raw, options, result=result)
                    if not timestamp(start) <= detected_at <= timestamp(end) or current != expected:
                        raise QueryError("미리보기 이후 Offense 또는 분류가 변경되어 다시 미리보기 하세요.")
                    if existing and existing.origin and existing.origin != origin(options):
                        raise QueryError("다른 QRadar 환경의 Offense입니다. DB를 분리하세요.")
                    was_complete = bool(existing and existing.status in ("수집 완료", "분류 완료"))
                    if (was_complete and existing.raw_json == raw and result.state == "분류 완료"
                            and existing.snapshot.get("plans") == result.plans):
                        db.commit()
                        update_item(engine, run_id, offense_id, "duplicate", "동일 원본 및 정책 유지", trace_id)
                        continue
                    await collect(db, client, key=offense_id, selected_events=[raw])
                    offense = db.get(Offense, offense_id)
                    if offense is None:
                        raise QueryError("Offense 수집 결과가 저장되지 않았습니다.")
                    state = offense.status
                    if state == "제외":
                        item_status = "excluded"
                    elif state in UNCLASSIFIED:
                        item_status = "unclassified"
                    elif state in ("수집 완료", "분류 완료") and was_complete:
                        item_status = "duplicate"
                    elif state in ("수집 완료", "분류 완료"):
                        item_status = "success"
                    else:
                        item_status = "failed"
                    reason = offense.reason
                    db.commit()
                update_item(engine, run_id, offense_id, item_status, reason, trace_id)
            except RemoteError as exc:
                update_item(engine, run_id, offense_id, "failed", str(exc), trace_id)
            except (QueryError, ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
                reason = str(exc) if isinstance(exc, QueryError) else "QRadar 응답 필드 또는 값 형식 오류"
                update_item(engine, run_id, offense_id, "failed", reason, trace_id)
            except SQLAlchemyError:
                log.event("collection", "DATABASE", "ERROR", trace_id=trace_id)
                update_item(engine, run_id, offense_id, "failed", "DB 저장 실패", trace_id)

    with Session(engine) as db:
        run = db.get(CollectionRun, run_id)
        counts = run.counts or {}
        run.status = "partial" if counts.get("failed", 0) else "completed"
        run.completed_at = datetime.now(UTC)
        final_counts = dict(run.counts)
        db.commit()
    log.event("collection", "COMPLETE", trace_id=trace_id, mode=options.mode,
              counts=final_counts)


def execute_run(engine, collection_lock, ariel_lock, run_id, options, transport, mock_client):
    with Session(engine) as db:
        run = db.get(CollectionRun, run_id)
        trace_id = run.trace_id if run else ""
    token = log.TRACE.set(trace_id)
    try:
        with collection_lock:
            asyncio.run(process_run(engine, run_id, options, transport, ariel_lock, mock_client))
    except Exception:
        fail_run(engine, run_id, trace_id, "수집 작업을 완료하지 못했습니다. 진단 Trace ID를 확인하세요.")
    finally:
        log.TRACE.reset(token)


@router.get("/status")
def status(request: Request, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    latest = db.scalar(select(CollectionRun).order_by(CollectionRun.created_at.desc()).limit(1))
    last_completed = db.scalar(select(CollectionRun.completed_at).where(
        CollectionRun.completed_at.is_not(None)).order_by(CollectionRun.completed_at.desc()).limit(1))
    mode = request.app.state.connection.mode
    checks = request.app.state.last_checks
    connection = "Mock 준비" if mode == "mock" else checks.get("API 인증", "미확인")
    return {
        "mode": mode,
        "connection": connection,
        "last_collection_at": last_completed,
        "latest_run": public_run(db, latest) if latest else None,
    }


@router.post("/preview")
def preview(data: PreviewRequest, request: Request, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    options: Options = request.app.state.connection
    client = request.app.state.qradar if options.mode == "mock" else create_client(
        options.mode, connection=options, demo=True,
        transport=getattr(request.app.state, "test_transport", None),
    )
    start, end = timestamp(data.start), timestamp(data.end)
    limit = min(data.limit, options.max_rows)
    try:
        if data.offense_id is not None:
            raw = asyncio.run(client.get_event(data.offense_id))
            raw_rows = [raw] if raw else []
        else:
            params = {"period": (int(start.timestamp() * 1000), int(end.timestamp() * 1000))} if options.mode == "real" else {}
            result = asyncio.run(client.list_events(offset=data.offset, limit=limit, **params))
            if result.state != "complete":
                raise RemoteError("QRadar Offense 목록 조회 실패")
            raw_rows = list(result.rows)
    except (RemoteError, ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
        detail = str(exc) if isinstance(exc, RemoteError) else "QRadar Offense 응답 형식 오류"
        return preview_failure(options, client, detail, 502)

    rule_names = {row.id: row.name for row in db.scalars(select(Rule))}
    rows = []
    for raw in raw_rows:
        if not raw:
            continue
        try:
            event = normalize(raw, rule_names, allow_mock_default=options.mode == "mock")
            detected_at = datetime.fromisoformat(event["start_time"])
            if not start <= timestamp(detected_at) <= end:
                continue
            if not matches_filters(raw, event, data):
                continue
            rows.append(preview_record(db, event, raw, options))
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            return preview_failure(options, client, "QRadar Offense 응답 필드 또는 시간 형식 오류", 502)
    if data.offense_id is not None and not rows:
        return preview_failure(options, client, "선택한 Offense가 조회 조건에 없습니다.", 404)

    now = datetime.now(UTC)
    db.execute(delete(CollectionPreview).where(CollectionPreview.expires_at < now))
    preview_id = uuid4().hex
    ids = [row["id"] for row in rows]
    db.add(CollectionPreview(id=preview_id, mode=options.mode, start_at=start, end_at=end,
                            offense_ids=ids, records=rows, expires_at=now + timedelta(minutes=10),
                            confirmed_at=None))
    return {
        "preview_id": preview_id,
        "mode": options.mode,
        "expires_at": now + timedelta(minutes=10),
        "truncated": data.offense_id is None and len(raw_rows) >= limit,
        "offset": data.offset, "limit": limit, "scanned": len(raw_rows),
        "offenses": rows,
    }


@router.post("/runs", status_code=202)
def start_run(data: RunRequest, request: Request, db: DB, background: BackgroundTasks):
    if request.app.state.empty_profile and request.app.state.connection.mode == "mock":
        raise HTTPException(409, "Mock 수집은 별도의 시연 DB에서 실행하세요.")
    preview = db.get(CollectionPreview, data.preview_id)
    if not preview or preview.confirmed_at is not None:
        raise HTTPException(409, "미리보기가 없거나 이미 사용되었습니다. 다시 조회하세요.")
    if timestamp(preview.expires_at) <= datetime.now(UTC):
        raise HTTPException(409, "미리보기가 만료되었습니다. 다시 조회하세요.")
    options: Options = request.app.state.connection
    if preview.records and "fingerprint" not in preview.records[0]:
        raise HTTPException(409, "업데이트 전 미리보기입니다. 다시 조회하세요.")
    if options.mode != preview.mode:
        raise HTTPException(409, "QRadar 모드가 변경되었습니다. 다시 미리보기 하세요.")
    if not set(data.offense_ids) <= set(preview.offense_ids):
        raise HTTPException(409, "미리보기에서 선택한 Offense만 수집할 수 있습니다.")

    now = datetime.now(UTC)
    trace_id = log.TRACE.get() or log.new_id()
    run_id = uuid4().hex
    scope = {
        "start": preview.start_at.isoformat(),
        "end": preview.end_at.isoformat(),
        "offense_ids": data.offense_ids,
        "records": [record for record in preview.records if record["id"] in data.offense_ids],
    }
    db.add(CollectionRun(id=run_id, mode=options.mode, status="pending", scope=scope,
                         counts={key: 0 for key in COUNT_KEYS}, trace_id=trace_id, reason=""))
    db.add_all(CollectionRunItem(run_id=run_id, offense_id=offense_id, status="pending",
                                 reason="", trace_id=trace_id) for offense_id in data.offense_ids)
    preview.confirmed_at = now
    background.add_task(
        execute_run, request.app.state.engine, request.app.state.collection_lock,
        request.app.state.ariel_lock, run_id, options,
        getattr(request.app.state, "test_transport", None),
        request.app.state.qradar,
    )
    return {"id": run_id, "status": "pending", "trace_id": trace_id}


@router.get("/runs")
def history(db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return [public_run(db, run) for run in db.scalars(
        select(CollectionRun).order_by(CollectionRun.created_at.desc()).limit(30)
    )]


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if len(run_id) != 32:
        raise HTTPException(404)
    return public_run(db, require(db, CollectionRun, run_id))


@router.get("/retention")
def retention(db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    policy = db.get(LogRetentionPolicy, 1)
    return {
        "retention_days": policy.retention_days if policy else None,
        "automatic_deletion": False,
    }


@router.put("/retention")
def set_retention(data: RetentionRequest, db: DB):
    policy = db.get(LogRetentionPolicy, 1)
    if policy is None:
        policy = LogRetentionPolicy(id=1, retention_days=data.retention_days, automatic_deletion=False)
        db.add(policy)
    else:
        policy.retention_days = data.retention_days
        policy.automatic_deletion = False
    return {"retention_days": policy.retention_days, "automatic_deletion": False}
