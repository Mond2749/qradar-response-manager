"""관리자 연동 시험, 초안 재조회 승인, 정책 출력 및 접근 관리."""
import asyncio
import re
from datetime import datetime, timezone, timedelta, date
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, AwareDatetime
from typing import Literal
from ...aql import QueryError, render, bounded_query, numeric_id, field_value
from ...classification import normalize
from ...qradar import create_client
from ...qradar.inspect import normalize_offense, offense_scope_signature, structure
from ...qradar.live import RemoteError
from ... import diagnostics as log


def administrator(request: Request):
    if not getattr(request.app.state, "fixture", False) and getattr(request.state, "role", "") != "admin":
        raise HTTPException(403, "관리자 로그인 필요")


router = APIRouter(prefix="/rc2", tags=["RC.2 진단 도구"], dependencies=[Depends(administrator)])


class TestQuery(BaseModel):
    offense_id: int = Field(gt=0, le=2147483647)
    source_ids: list[int] = Field(default_factory=list, max_length=100)
    aql: str = Field("SELECT * FROM events WHERE INOFFENSE({{offense_id}})", min_length=1, max_length=10000)
    stage: Literal["logs", "summary"] = "logs"
    user_id_field: str = Field("username", min_length=1, max_length=100)
    minutes: int = Field(60, ge=1, le=2880)
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None


class Confirmation(BaseModel):
    preview_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: Literal[True]


def client_for(state, options):
    return create_client(options.mode, demo=True, connection=options, transport=getattr(state, "test_transport", None))


async def prepare(client, options, data):
    if data.minutes > options.max_minutes:
        raise QueryError("연동 설정 최대 조회 기간을 초과합니다.")
    if bool(data.start) != bool(data.end):
        raise QueryError("조회 시간을 모두 입력하거나 둘 다 비우세요.")
    raw = await client.get_event(data.offense_id)
    if not raw:
        raise QueryError("Offense를 찾을 수 없습니다.")
    event = normalize(raw, allow_mock_default=options.mode == "mock")
    if event["incomplete_sources"]:
        raise QueryError("Offense 로그소스 목록 확인 필요")
    sources = sorted(set(data.source_ids or event["source_ids"]))
    if not sources or any(sid <= 0 or sid not in event["source_ids"] for sid in sources):
        raise QueryError("Offense에 포함된 로그소스 ID만 선택할 수 있습니다.")
    query = data.aql.strip()
    # Concrete ID is supported for a single diagnostic, never in policy storage.
    query = re.sub(r"\bINOFFENSE\(\s*(\d{1,10})\s*\)", lambda m:
                   "INOFFENSE({{offense_id}})" if int(m[1]) == data.offense_id else m[0], query, flags=re.I)
    plan = {"id":None, "identity_mode":"events", "query_mode":"offense", "aql":query,
            "minutes":data.minutes, "max_rows":options.max_rows, "timeout":options.search_timeout,
            "user_id_field":data.user_id_field, "user_name_field":"username", "summary_aql":query}
    rendered, selected, uid, start, end = render(plan, event, sources, data.stage, start=data.start, end=data.end)
    scope = {"query":bounded_query(rendered, selected, options.max_rows + 1),
             "source_ids":selected, "offense_id":data.offense_id,
             "offense_sources":event["source_ids"], "start":start.isoformat(), "end":end.isoformat(),
             "signature":offense_scope_signature(raw, normalize_offense(raw)),
             "max_rows":options.max_rows, "mode":options.mode, "stage":data.stage}
    return scope, plan, event, rendered, start, end


@router.post("/aql/preview")
def preview(data: TestQuery, request: Request):
    state = request.app.state
    options = state.connection
    if not state.ariel_lock.acquire(blocking=False):
        raise HTTPException(409, "다른 QRadar 작업 진행 중")
    try:
        scope, *_ = asyncio.run(prepare(client_for(state, options), options, data))
    except (QueryError, RemoteError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None
    finally:
        state.ariel_lock.release()
    key = uuid4().hex
    now = monotonic()
    with state.aql_preview_lock:
        cache = state.rc2_previews
        for k in list(cache):
            if cache[k]["expires"] <= now:
                del cache[k]
        if len(cache) >= 50:
            del cache[min(cache, key=lambda k: cache[k]["expires"])]
        cache[key] = dict(options=options, data=data, scope=scope, expires=now + 120,
                          actor=getattr(request.state, "name", "fixture"))
    return {**scope, "preview_id":key, "expires_seconds":120}


@router.post("/aql/confirm")
def confirm(data: Confirmation, request: Request):
    state = request.app.state
    with state.aql_preview_lock:
        item = state.rc2_previews.pop(data.preview_id, None)
    if not item or item.get("kind") is not None or item["expires"] <= monotonic() or item["actor"] != getattr(request.state, "name", "fixture"):
        raise HTTPException(409, "미리보기 만료 또는 승인자 불일치")
    options = state.connection
    if options is not item["options"]:
        raise HTTPException(409, "연동 설정 변경 · 다시 미리보기")
    if not state.ariel_lock.acquire(blocking=False):
        raise HTTPException(409, "다른 QRadar 작업 진행 중")
    token = log.SEARCH.set(log.new_id())
    client = client_for(state, options)
    async def search():
        scope, plan, event, query, start, end = await prepare(client, options, item["data"])
        if scope != item["scope"]:
            raise QueryError("Offense 또는 검색 범위 변경 · 다시 미리보기")
        result = await client.query_logs(event_id=str(event["id"]), aql=query, plan=plan, event=event,
                                         source_ids=scope["source_ids"], start=start, end=end,
                                         rule_ids=[r["id"] for r in event["rules"]], anchor=event["start_time"],
                                         stage=scope["stage"], diagnostic_sample=True)
        if result.state not in ("complete", "partial"):
            raise QueryError("결과 제한 또는 미완료")
        rows = result.rows
        if options.mode == "mock" and scope["stage"] == "summary":
            from ...mock_query import aggregate, summary_spec
            _, groups, fields = summary_spec(plan, " ".join(plan["summary_aql"].split()))
            rows = aggregate(rows, groups, fields)
        if len(rows) > options.max_rows:
            rows = rows[:options.max_rows]
        for row in rows:
            if field_value(row,"offense_id") is not None and numeric_id(field_value(row,"offense_id")) != event["id"]:
                raise QueryError("Offense 범위 불일치")
            if field_value(row,"logsourceid") is not None and numeric_id(field_value(row,"logsourceid")) not in scope["source_ids"]:
                raise QueryError("로그소스 범위 불일치")
        partial = result.state == "partial" or len(result.rows) > options.max_rows
        return {"status":"샘플 · 전체 결과 아님" if partial else "완료", "count":len(rows),
                "search_record_count":result.total, "fields":sorted({k for r in rows for k in r}),
                "masked_rows":[structure(r) for r in rows[:10]], "query":scope["query"],
                "note":"Mock은 합성 원본 필드로 시연합니다." if options.mode == "mock" else "값 마스킹 · 운영 수집 미반영"}
    try:
        result = asyncio.run(search())
        return {**result, "trace_id":log.TRACE.get(), "calls":getattr(client,"calls",[])}
    except (QueryError, RemoteError, ValueError, TimeoutError, KeyError) as exc:
        return {"status":"오류", "error":str(exc) or "시간 초과", "trace_id":log.TRACE.get(),
                "calls":getattr(client,"calls",[])}
    finally:
        log.SEARCH.reset(token)
        state.ariel_lock.release()


from ...access import SecurityPolicy, security_policy
from ...database import DB, require
from ...models import Control


@router.get("/security")
def get_security(db: DB):
    import os
    policy = security_policy(db)
    return {**policy.model_dump(), "lockout":f"{policy.login_attempts}회 / {policy.lockout_minutes}분",
            "password_storage":"scrypt + salt", "next_login":True, "failure_scope":"계정 ID 및 접속 IP",
            "https_cookie":os.getenv("QRM_HTTPS")=="1", "audit_enabled":True}


@router.put("/security")
def update_security(data: SecurityPolicy, db: DB, request: Request):
    if data.idle_minutes > data.absolute_minutes:
        raise HTTPException(422, "유휴 세션 시간이 전체 세션 시간보다 길 수 없습니다.")
    old = security_policy(db).model_dump()
    row = db.get(Control, "security:local") or Control(key="security:local", data={})
    row.data = data.model_dump()
    db.add(row)
    request.state.account_change = {"before":old, "after":row.data}
    return {"saved":True, "note":"로그인 제한은 다음 시도부터, 세션 및 비밀번호는 새 로그인/변경부터 적용합니다."}


@router.get("/clock")
def clock_status(db: DB):
    import os
    import subprocess
    from pathlib import Path
    now = datetime.now(timezone.utc)
    result = {"utc":now.isoformat(), "kst":now.astimezone(timezone(timedelta(hours=9))).isoformat(),
              "expected":security_policy(db).ntp_expected, "source":"미확인", "status":"미확인", "output":""}
    try:
        if os.name == "nt":
            command = [str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/w32tm.exe"),
                       "/query", "/status"]
        else:
            command = ["/usr/bin/timedatectl", "show", "--property=NTPSynchronized", "--value"]
        completed = subprocess.run(command, shell=False, timeout=5, capture_output=True, check=False)
        # Read only, do not change NTP configuration. The administrator interprets
        # the OS report; a successful command alone does not prove synchronization.
        text = completed.stdout.decode("utf-8" if os.name != "nt" else "mbcs", errors="replace")[:3000]
        result.update(status="OS 상태 조회 성공 · 출력 확인" if completed.returncode == 0 else "NTP 상태 조회 실패",
                      output=text if completed.returncode == 0 else "")
        if os.name == "nt":
            source = subprocess.run([command[0], "/query", "/source"], shell=False, timeout=5, capture_output=True)
            if source.returncode == 0:
                result["source"] = source.stdout.decode("mbcs",errors="replace").strip()[:300]
        elif completed.returncode == 0:
            result["status"] = "OS NTP 동기화 보고: " + ("예" if text.strip()=="yes" else "아니오/미확인")
        if result["expected"]:
            result["expected_match"] = result["source"].casefold()==result["expected"].casefold() if result["source"]!="미확인" else None
    except (OSError, subprocess.TimeoutExpired):
        result["status"] = "OS 시간 동기화 도구 없음 또는 응답 시간 초과"
    return result


from fastapi import BackgroundTasks
from ...models import Offense
from ...collection import origin


@router.get("/offenses/{key}")
def local_offense(key: int, db: DB):
    from ...database import require
    from ...models import Execution, Subject
    from sqlalchemy import select
    row = require(db, Offense, key)
    recent = db.scalars(select(Execution).filter_by(offense_id=key).order_by(Execution.id.desc()).limit(5)).all()
    return {"id":key, "status":row.status, "reason":row.reason, "source_ids":row.logsource_ids,
            "service_id":row.service_id,"policy_id":row.policy_id,
            "plans":[{"policy_id":p.get("id"),"sources":p.get("sources"),"user_id_field":p.get("user_id_field"),
                      "user_name_field":p.get("user_name_field"),"field_mapping":p.get("field_mapping"),"query_mode":p.get("query_mode"),"minutes":p.get("minutes")}
                     for p in row.snapshot.get("plans", [])],
            "recent_aql":[{"stage":e.stage,"status":e.status,"count":e.count,"created_at":e.created_at} for e in recent],
            "scope_comparison":[{"policy_id":s.policy_id,**s.config["scope_stats"]}
                for s in db.scalars(select(Subject).filter_by(offense_id=key)) if s.config.get("scope_stats")]}


class Retry(BaseModel):
    offense_id: int = Field(gt=0, le=2147483647)
    confirmed: Literal[True]


@router.post("/retry")
def retry(data: Retry, request: Request, db: DB, background: BackgroundTasks):
    from ...database import require
    from .operations import reserve, perform
    row = require(db, Offense, data.offense_id)
    options = request.app.state.connection
    if row.origin != origin(options) or (request.app.state.empty_profile and options.mode != "real"):
        raise HTTPException(409, "수집 환경 불일치 또는 Real 연결 미설정")
    if row.status in ("수집 완료","제외","조회 중"):
        raise HTTPException(409, "이미 완료·제외·진행 중인 건은 기존 업무 화면에서 관리하세요.")
    reserve(request.app)
    background.add_task(perform, request.app, [data.offense_id])
    return {"id":data.offense_id, "status":"재처리 요청 · 작업 실행 이력에서 확인"}


def comparison_scope(key, db, options):
    from ...classification import classify
    from ...database import require
    import hashlib, json
    row=require(db,Offense,key)
    if options.mode != "real" or row.origin != origin(options):
        raise QueryError("기존 Offense와 동일한 Real 연결을 설정하세요.")
    event=row.event
    result=classify(db,event,row.manual_policy_id)
    if result.state != "분류 완료" or len(result.plans)!=1:
        raise QueryError("하나의 활성 업무 정책으로 분류된 Offense가 필요합니다.")
    plan=result.plans[0]
    if plan.get("query_mode") != "policy_user":
        raise QueryError("정책 화면에서 사용자·정책 전체 조회를 먼저 저장하세요.")
    if plan["minutes"]>options.max_minutes:
        raise QueryError("정책 조회 기간이 연결 설정의 최대 한도를 초과합니다.")
    from ...aql import KST
    scope,selected,_,start,end=render(plan,event,plan["sources"],"logs")
    proof,_,_,_,_=render(plan,event,plan["sources"],"evidence")
    # Only the local administrator sees the approved template. Do not send raw
    # rows or the rendered personal identifier in the comparison response.
    fingerprint=hashlib.sha256(json.dumps([event,plan,scope,proof],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return event,plan,{"offense_id":key,"policy_id":plan["id"],"policy":plan["name"],
                        "source_ids":selected,"start":start.isoformat(),"end":end.isoformat(),
                        "max_rows":plan["max_rows"],"policy_aql":plan["aql"],
                        "note":(f"업무일 {start.astimezone(KST).date()} KST · 지연 허용 {plan['minutes']-1440}분 · 표시된 검색 기간은 수신 기준입니다."
                                if plan.get("aggregation",{}).get("period_mode")=="day_kst" else "Offense 근거와 동일 조건의 전체 조회. 저장 변경 없음."),
                        "fingerprint":fingerprint}


class CompareRequest(BaseModel):
    offense_id: int = Field(gt=0,le=2147483647)


@router.post("/policy-compare/preview")
def compare_preview(data: CompareRequest, request: Request, db: DB):
    state=request.app.state
    options=state.connection
    try:
        _,_,scope=comparison_scope(data.offense_id,db,options)
    except QueryError as exc:
        raise HTTPException(422,str(exc)) from None
    key=uuid4().hex
    with state.aql_preview_lock:
        cache=state.rc2_previews
        now=monotonic()
        for k in list(cache):
            if cache[k]["expires"]<=now:
                del cache[k]
        if len(cache)>=50:
            del cache[min(cache,key=lambda k:cache[k]["expires"])]
        cache[key]={"kind":"policy_compare","options":options,"scope":scope,"expires":now+120,
                    "actor":getattr(request.state,"name","fixture")}
    return {**scope,"preview_id":key,"expires_seconds":120}


@router.post("/policy-compare/confirm")
def compare_confirm(data: Confirmation, request: Request, db: DB):
    from ...collection import fetch_raw, validate_identity
    state=request.app.state
    with state.aql_preview_lock:
        item=state.rc2_previews.pop(data.preview_id,None)
    if not item or item.get("kind")!="policy_compare" or item["expires"]<=monotonic() or item["actor"]!=getattr(request.state,"name","fixture"):
        raise HTTPException(409,"비교 승인 만료 또는 승인자 불일치")
    options=state.connection
    if options is not item["options"]:
        raise HTTPException(409,"연결 설정 변경 · 다시 미리보기")
    if not state.ariel_lock.acquire(blocking=False):
        raise HTTPException(409,"다른 QRadar 작업 진행 중")
    try:
        event,plan,scope=comparison_scope(item["scope"]["offense_id"],db,options)
        if scope!=item["scope"]:
            raise QueryError("Offense 또는 정책 조회 범위 변경 · 다시 미리보기")
        # Comparison is explicitly read-only: discard production Execution
        # objects, retaining only ordinary masked operational logs/audit.
        class Discard:
            def add(self, value):
                pass
        stats={}
        ids,rows=asyncio.run(fetch_raw(Discard(),client_for(state,options),plan,event,stats))
        validate_identity(plan,ids,rows)
        return {"status":"완료",**stats,"note":"비교 전용 · 기존 소명 자료 및 발송 이력 변경 없음"}
    except (QueryError,RemoteError,ValueError,TimeoutError,KeyError) as exc:
        raise HTTPException(422,str(exc) or "비교 실패") from None
    finally:
        state.ariel_lock.release()


def refresh_target(db, key, plan):
    """Only replace one unsent, ungrouped draft's existing detailed rows."""
    from sqlalchemy import select
    from ...models import Subject, LogRow, Dispatch
    from .reviews import members, stage
    offense = require(db, Offense, key)
    if offense.status != "수집 완료":
        raise HTTPException(409, "수집 완료 후 메일 작성 상태인 Offense만 자료를 갱신할 수 있습니다.")
    subjects = db.scalars(select(Subject).filter_by(offense_id=key)).all()
    if len(subjects) != 1:
        raise HTTPException(409, "한 대상자·한 정책으로 수집된 Offense만 갱신할 수 있습니다.")
    root = subjects[0]
    group = members(db, root)
    if (len(group) != 1 or root.progress != "소명 대기" or stage(group) != "메일 작성"
            or root.requested_at or root.completed_at or root.review.get("sent")
            or root.review.get("first_sent")
            or db.scalar(select(Dispatch.id).where(Dispatch.subject_id == root.id).limit(1))):
        raise HTTPException(409, "승인·발송 이력이 없고 묶이지 않은 메일 작성 건만 갱신할 수 있습니다.")
    if (root.policy_id != plan["id"] or root.config.get("service_id") != plan["service_id"]
            or offense.policy_id != plan["id"] or offense.service_id != plan["service_id"]):
        raise HTTPException(409, "기존 시스템·정책과 현재 분류가 일치해야 합니다.")
    rows = db.scalars(select(LogRow).filter_by(offense_id=key).order_by(LogRow.sequence)).all()
    if not rows or any(row.subject_id != root.id or (row.user_id,row.user_name)!=(root.user_id,root.user_name) for row in rows):
        raise HTTPException(409, "기존 원본 로그와 대상자 연결을 확인하세요.")
    return root, rows


def refresh_scope(key, db, options):
    import hashlib, json
    event, plan, scope = comparison_scope(key, db, options)
    root, rows = refresh_target(db, key, plan)
    # Bind approval to current draft version and exact stored evidence.
    before = hashlib.sha256(json.dumps([r.payload for r in rows],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return event, plan, root, rows, {**scope, "subject_id":root.id,
        "review_version":root.review.get("version",0), "old_count":len(rows), "old_sha256":before,
        "note":scope["note"]+" 재조회 성공 시 기존 상세 로그를 교체합니다. 메일 초안은 보존되며 메일은 발송되지 않습니다."}


@router.post("/draft-refresh/preview")
def draft_refresh_preview(data: CompareRequest, request: Request, db: DB):
    state=request.app.state
    options=state.connection
    try:
        *_,scope=refresh_scope(data.offense_id,db,options)
    except QueryError as exc:
        raise HTTPException(422,str(exc)) from None
    key=uuid4().hex
    with state.aql_preview_lock:
        cache=state.rc2_previews
        now=monotonic()
        for k in list(cache):
            if cache[k]["expires"]<=now:
                del cache[k]
        if len(cache)>=50:
            del cache[min(cache,key=lambda k:cache[k]["expires"])]
        cache[key]={"kind":"draft_refresh","options":options,"scope":scope,"expires":now+120,
                    "actor":getattr(request.state,"name","fixture")}
    return {**scope,"preview_id":key,"expires_seconds":120}


@router.post("/draft-refresh/confirm")
def draft_refresh_confirm(data: Confirmation, request: Request, db: DB):
    from sqlalchemy import delete
    from ...collection import fetch_raw, validate_identity, identify
    from ...classification import decision
    from ...models import LogRow
    from .reviews import record
    import hashlib, json
    state=request.app.state
    with state.aql_preview_lock:
        item=state.rc2_previews.pop(data.preview_id,None)
    if not item or item.get("kind")!="draft_refresh" or item["expires"]<=monotonic() or item["actor"]!=getattr(request.state,"name","fixture"):
        raise HTTPException(409,"자료 갱신 승인 만료 또는 승인자 불일치")
    options=state.connection
    if options is not item["options"]:
        raise HTTPException(409,"연결 설정 변경 · 다시 미리보기")
    if not state.ariel_lock.acquire(blocking=False):
        raise HTTPException(409,"다른 QRadar 작업 진행 중")
    try:
        event,plan,root,old_rows,scope=refresh_scope(item["scope"]["offense_id"],db,options)
        if scope!=item["scope"]:
            raise QueryError("Offense·대상자·초안·정책 변경 · 미리보기를 다시 실행하세요.")
        stats={}
        ids,rows=asyncio.run(fetch_raw(db,client_for(state,options),plan,event,stats))
        validate_identity(plan,ids,rows)
        if not rows or ids!={root.user_id} or {identify(row,plan) for row in rows}!={(root.user_id,root.user_name)}:
            raise QueryError("기존 대상자와 재조회 결과가 일치하지 않습니다. 기존 자료 보존.")
        # Validate all rows before deleting anything. DB dependency commits
        # atomically and rolls back on any exception (including failed insert).
        old_count=len(old_rows)
        new_hash=hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        offense=require(db,Offense,root.offense_id)
        before={"count":old_count,"sha256":scope["old_sha256"],"scope_stats":root.config.get("scope_stats")}
        db.execute(delete(LogRow).where(LogRow.offense_id==offense.id))
        db.flush()
        for sequence,payload in enumerate(rows,1):
            db.add(LogRow(offense_id=offense.id,sequence=sequence,payload=payload,user_id=root.user_id,
                          user_name=root.user_name,subject_id=root.id))
        root.config={**plan,"scope_stats":stats,"raw_count":len(rows),"summary_count":0}
        offense.snapshot={**{k:v for k,v in offense.snapshot.items() if k!="classification"},"plans":[plan]}
        change={"before":before,"after":{"count":len(rows),"sha256":new_hash,"scope_stats":stats},
                "time":datetime.now(timezone.utc).isoformat(),"actor":getattr(request.state,"name","fixture")}
        record(root,f"승인 전 상세 로그 갱신 · {old_count}건 → {len(rows)}건",
               raw_refreshes=[*root.review.get("raw_refreshes",[]),change])
        decision(db,offense,"수집 완료",f"메일 작성 자료 갱신 · {old_count}건 → {len(rows)}건")
        db.flush()
        return {"status":"완료","offense_id":offense.id,"subject_id":root.id,"old_count":old_count,
                **stats,"review_version":root.review["version"],
                "note":"상세 자료 교체 완료 · 저장된 초안 유지 · 메일은 발송하지 않았습니다. 메일 화면 새로고침 후 최종 검토하세요."}
    except (QueryError, RemoteError, ValueError, TimeoutError, KeyError) as exc:
        raise HTTPException(422,str(exc) or "자료 갱신 실패 · 기존 자료 보존") from None
    finally:
        state.ariel_lock.release()


# Policy Excel settings use the existing template/revision tables.
from ...models import DocumentTemplate, Policy
from .templates import (TemplateColumn, TemplateInput, available_fields, resolve_template,
                        create_template, update_template, BUILTIN_VARIABLES)


def excel_policy_data(db, key):
    policy = require(db, Policy, key)
    fields = available_fields(db, policy_id=key)
    current = resolve_template(db, "excel", policy.service_id, key, fields=fields)
    exact = current.id and current.policy_id == key
    return {"policy_id": key, "policy": policy.name, "template_id": current.id if exact else None,
            "version": current.version if exact else 0, "columns": current.columns,
            "fields": fields, "inherited": not bool(exact)}


class PolicyExcelSettings(BaseModel):
    template_id: int | None = None
    version: int
    columns: list[TemplateColumn] = Field(min_length=1, max_length=50)


@router.get("/excel-policy/{key}")
def get_excel_policy(key: int, db: DB):
    return excel_policy_data(db, key)


@router.put("/excel-policy/{key}")
def save_excel_policy(key: int, data: PolicyExcelSettings, db: DB):
    policy = require(db, Policy, key)
    current = excel_policy_data(db, key)
    if (data.template_id, data.version) != (current["template_id"], current["version"]):
        raise HTTPException(409, "정책 템플릿이 변경되었습니다. 다시 불러오세요.")
    allowed = {"log." + field for field in current["fields"]} | BUILTIN_VARIABLES
    # Preserve an existing explicitly configured column even if the latest
    # collected sample did not contain the field.
    allowed |= {c["variable"] for c in current["columns"] if c["variable"] != "log._qrm_verified_scope"}
    if any(c.variable not in allowed or c.variable == "log._qrm_verified_scope" for c in data.columns):
        raise HTTPException(422, "해당 정책의 반환 필드 또는 기본 변수만 선택하세요.")
    previous = db.get(DocumentTemplate, data.template_id) if data.template_id else None
    inherited = resolve_template(db, "excel", policy.service_id, key)
    name = previous.name if previous else f"정책 {key} 상세 탐지 Excel"
    template = TemplateInput(name=name, policy_id=key, service_id=policy.service_id,
                             options=inherited.options or None, columns=data.columns, active=True)
    if previous:
        update_template("excel", previous.id, template, db)
    else:
        create_template("excel", template, db)
    db.flush()
    return excel_policy_data(db, key)

from .catalog_sync import CatalogSchedule, view as catalog_view, configure as catalog_configure

@router.get("/catalog-sync")
def catalog_sync_status(db: DB, request: Request):
    return catalog_view(db,request.app.state)

@router.put("/catalog-sync")
def catalog_sync_config(data:CatalogSchedule,db:DB,request:Request):
    before=catalog_view(db,request.app.state)
    result=catalog_configure(data,db,request.app.state)
    request.state.account_change={"before":{k:before.get(k) for k in ("enabled","minutes","sources","rules")},
                                  "after":data.model_dump()}
    return result

@router.get("/audit-export")
def audit_export(db: DB, start:date, end:date):
    from ...models import Audit
    from .templates import safe_cell, kst, workbook_response
    from types import SimpleNamespace
    from sqlalchemy import select
    import json
    if end<start or (end-start).days>90:
        raise HTTPException(422,"감사 로그 조회 기간은 최대 91일입니다.")
    local=timezone(timedelta(hours=9))
    begin=datetime.combine(start,datetime.min.time(),local).astimezone(timezone.utc).isoformat()
    finish=datetime.combine(end+timedelta(days=1),datetime.min.time(),local).astimezone(timezone.utc).isoformat()
    items=db.scalars(select(Audit).where(Audit.data["time"].as_string()>=begin,
                                   Audit.data["time"].as_string()<finish).order_by(Audit.id).limit(10001)).all()
    if len(items)>10000:
        raise HTTPException(422,"10,000건 초과 · 기간을 좁히세요.")
    headers=["시각(KST)","작업자","접속 IP","Trace ID","요청","경로","대상","결과","설정 변경"]
    rows=[]
    for item in items:
        a=item.data
        change={k:a[k] for k in ("before","after","password_reset") if k in a}
        rows.append([safe_cell(v) for v in [kst(a["time"]),a.get("actor",""),a.get("client_ip",""),a.get("trace_id",""),a.get("method",""),a.get("route",""),
                json.dumps(a.get("target",{}),ensure_ascii=False),a.get("status",""),json.dumps(change,ensure_ascii=False)]])
    return workbook_response(SimpleNamespace(columns=[{"label":k} for k in headers],options={"filename":"audit.xlsx","sheet":"감사 로그"}),rows,"audit.xlsx")
