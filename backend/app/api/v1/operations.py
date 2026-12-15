"""RC 단일 서버 작업. 예약 수집에는 메일 호출 경로가 없다."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import shutil
import time
from threading import Thread, Event
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ...database import DB, require
from ...models import Audit, Control, CollectionRun, CollectionRunItem, Offense, Policy, Subject
from ...collection import origin
from ... import diagnostics, smtp
from . import collection as c

router = APIRouter(prefix="/ops")
UTC = timezone.utc


class Schedule(BaseModel):
    enabled: bool = False
    minutes: int = Field(60, ge=1,le=1440)
    window: int = Field(1440,ge=1,le=43200)
    overlap: int = Field(2,ge=1,le=1440)
    policies: list[int] = Field(default_factory=list,max_length=1000)
    retries: int = Field(2,ge=0,le=3)
    jdbc_minutes: int = Field(0,ge=0,le=10080)


def state(db):
    return db.get(Control,"schedule") or Control(key="schedule",data=Schedule().model_dump())


def metrics():
    import platform
    try:
        if platform.system()=="Linux":
            from pathlib import Path
            mem={a.split(":")[0]:int(a.split()[1]) for a in Path("/proc/meminfo").read_text().splitlines()}
            return f"CPU 부하 {os.getloadavg()[0]:.2f} · 메모리 {100*(1-mem['MemAvailable']/mem['MemTotal']):.1f}%"
        if platform.system()=="Windows":
            import ctypes as ct
            values=(ct.c_uint32*16)()
            values[0]=64
            kernel=ct.windll.kernel32
            def times():
                a,b,c=ct.c_uint64(),ct.c_uint64(),ct.c_uint64()
                kernel.GetSystemTimes(ct.byref(a),ct.byref(b),ct.byref(c))
                return a.value,b.value+c.value
            idle,start=times()
            time.sleep(.1)
            current,end=times()
            if kernel.GlobalMemoryStatusEx(ct.byref(values)) and end>start:
                return f"CPU {100*(1-(current-idle)/(end-start)):.1f}% · 메모리 {values[1]}%"
    except (ValueError,OSError,KeyError,IndexError):
        pass
    return "시스템 지표 확인 불가"


def free():
    return shutil.disk_usage(diagnostics.folder().parent).free//1048576


@router.get("")
def status(request:Request,db:DB):
    from .hr import saved_settings
    jobs = db.scalars(select(CollectionRunItem).order_by(CollectionRunItem.id.desc()).limit(80))
    return {"metrics":metrics(),"backups":backups(),"load":os.getloadavg()[0] if hasattr(os,"getloadavg") else None,
            "schedule":state(db).data, "disk":free(), "db":"연결", "qr":request.app.state.connection.mode,
            "smtp":smtp.settings(request).enabled, "jdbc":bool(saved_settings(db,request).jdbc_url),
            "jobs":[c.public_item(i) for i in jobs],
            "audit":[a.data for a in db.scalars(select(Audit).order_by(Audit.id.desc()).limit(50))],
            "errors":diagnostics.recent("error",maximum=5),
            "versions":[{"policy":r.key,"count":len(r.data["versions"])} for r in db.scalars(
                select(Control).where(Control.key.like("policy:%")))]}


@router.put("/schedule")
def configure(data:Schedule,request:Request,db:DB):
    record = state(db)
    if request.app.state.rc_busy.is_set():
        raise HTTPException(409,"작업 중입니다.")
    src = origin(request.app.state.connection)
    prev = record.data if record.data.get("source")==src else {}
    record.data = {**prev,**data.model_dump(),"source":src,"next":None}
    db.add(record)
    return record.data


def run_window(app, cfg, ids, trace):
    now = datetime.now(UTC)
    start = (datetime.fromisoformat(cfg["resume_start"]) if cfg.get("resume_start") and not ids else
             datetime.fromisoformat(cfg["last"])-timedelta(minutes=cfg["overlap"])
             if cfg.get("last") and not ids else now-timedelta(minutes=cfg["window"]))
    request = SimpleNamespace(app=app)
    options = app.state.connection
    if cfg.get("source",origin(options))!=origin(options) or (app.state.empty_profile and options.mode=="mock"):
        raise HTTPException(409,"연결 모드와 수집 설정을 확인하세요.")
    if free()<512:
        raise HTTPException(409,"디스크 여유 공간 부족")
    counts = dict.fromkeys(c.COUNT_KEYS,0)
    seen = set()
    offset = 0
    for page in range(len(ids) if ids else 1000):
        if app.state.connection is not options:
            raise HTTPException(409,"수집 중 연결 설정 변경")
        with Session(app.state.engine,expire_on_commit=False) as db:
            if ids:
                stored=db.get(Offense,ids[page])
                if stored:
                    if stored.origin!=origin(options):
                        raise HTTPException(409,"다른 연결의 Offense입니다.")
                    job_id = uuid4().hex
                    db.add(CollectionRun(id=job_id,mode=options.mode,status="pending",scope={
                        "retry":True,"source":origin(options),"offense_ids":[stored.id],"records":[],
                        "start":start.isoformat(),"end":now.isoformat()},
                        counts=dict.fromkeys(c.COUNT_KEYS,0),trace_id=trace,reason="실패 단계 재처리"))
                    db.add(CollectionRunItem(run_id=job_id, offense_id=stored.id, status="pending",
                                             reason="",trace_id=trace))
                    db.commit()
                    try:
                        asyncio.run(c.process_run(app.state.engine,job_id,options,getattr(app.state,"test_transport",None),
                                                  app.state.ariel_lock,app.state.qradar))
                    except Exception:
                        c.fail_run(app.state.engine,job_id,trace,"재처리 실패 · Trace ID 확인")
                        raise
                    for key, value in db.get(CollectionRun,job_id).counts.items():
                        counts[key]+=value
                    continue
            data = c.PreviewRequest(start=start,end=now,limit=100,offset=offset,offense_id=ids[page] if ids else None)
            for retry in range(cfg["retries"]+1):
                preview = c.preview(data,request,db,Response())
                if isinstance(preview,dict):
                    break
                if retry == cfg["retries"]:
                    raise HTTPException(409,"페이지 조회 실패")
                time.sleep(2**retry)
            selected = []
            for row in preview["offenses"]:
                key = row["id"]
                if key in seen:
                    raise HTTPException(409,"페이지 중복 감지 · 구간 재조회 필요")
                seen.add(key)
                existing = db.get(Offense,key)
                if existing and existing.origin!=origin(options):
                    raise HTTPException(409,"다른 QRadar 인스턴스입니다. 별도 DB를 사용하세요.")
                if existing and (not ids or existing.status=="수집 완료"):
                    unresolved = (existing.status in ("조회 실패","식별 오류","시간 초과","조회 중","분류 완료","결과 없음")
                                  or (existing.status=="검토 필요" and existing.snapshot.get("plans"))
                                  or any(s.config.get("summary_result")==[] for s in
                                         db.scalars(select(Subject).filter_by(offense_id=key))))
                    counts["failed" if unresolved else "duplicate"]+=1
                    continue
                if cfg["policies"] and not ids and not set(row["policy_ids"]).issubset(cfg["policies"]):
                    continue
                selected.append(key)
            if selected:
                result = c.start_run(c.RunRequest(preview_id=preview["preview_id"],confirmed=True,offense_ids=selected),
                                     request,db,BackgroundTasks())
                db.commit()
                try:
                    asyncio.run(c.process_run(app.state.engine,result["id"],options,getattr(app.state,"test_transport",None),
                                              app.state.ariel_lock,app.state.qradar))
                except Exception:
                    c.fail_run(app.state.engine,result["id"],trace,"수집 작업 중단 · 실패 단계 확인")
                    raise
                job = db.get(CollectionRun,result["id"])
                db.refresh(job)
                if job.status!="completed" and not job.counts.get("failed"):
                    raise HTTPException(409,"미완료 수집 · 구간 재확인 필요")
                for key,value in job.counts.items():
                    counts[key]+=value
            if not ids and not preview["truncated"]:
                break
            offset+=preview["scanned"]
    else:
        if not ids:
            raise HTTPException(409,"페이지 상한 도달 · 누락 구간 재확인 필요")
    return {"counts":counts,"start":start.isoformat(),"end":now.isoformat(),
            "result":"부분 실패" if counts["failed"] else "완료",
            **({"last":now.isoformat()} if not ids and not counts["failed"] else {})}


def perform(app,ids):
    trace = diagnostics.new_id()
    token = diagnostics.TRACE.set(trace)
    try:
        with app.state.collection_lock, Session(app.state.engine,expire_on_commit=False) as db:
            r = state(db)
            cfg = r.data
            if not ids and not cfg.get("resume_start"):
                anchor=(datetime.fromisoformat(cfg["last"])-timedelta(minutes=cfg["overlap"])
                        if cfg.get("last") else datetime.now(UTC)-timedelta(minutes=cfg["window"]))
                cfg={**cfg,"resume_start":anchor.isoformat()}
            r.data={**cfg,"trace":trace,"result":"진행 중","running":ids or []}
            db.add(r)
            db.commit()
            try:
                result = run_window(app,cfg,ids,trace)
            except Exception as exc:
                result={"result":exc.detail if isinstance(exc,HTTPException) else "수집 실패 · 연결 및 로그 확인"}
            if "last" in result:
                result["resume_start"]=None
            r.data={**r.data,**result,"running":None,"next":(datetime.now(UTC)+timedelta(minutes=cfg["minutes"])).isoformat()}
            db.commit()
    finally:
        diagnostics.TRACE.reset(token)
        app.state.rc_busy.clear()


def reserve(app):
    with app.state.rc_guard:
        if app.state.rc_busy.is_set() or app.state.collection_lock.locked():
            raise HTTPException(409,"다른 수집이 진행 중입니다.")
        app.state.rc_busy.set()


@router.post("/run")
def run(ids:list[int],request:Request,background:BackgroundTasks):
    if len(ids)>100 or len(ids)!=len(set(ids)):
        raise HTTPException(422,"중복 없이 최대 100건까지 선택하세요.")
    reserve(request.app)
    background.add_task(perform,request.app,ids)
    return {"status":"진행 중"}


def scheduler(app,stop):
    while not stop.wait(5):
        try:
            if app.state.rc_busy.is_set() or app.state.collection_lock.locked():
                continue
            from .catalog_sync import tick
            tick(app)
            with Session(app.state.engine) as db:
                cfg=state(db).data
                due = not cfg.get("next") or datetime.fromisoformat(cfg["next"])<=datetime.now(UTC)
                if cfg.get("jdbc_minutes") and (not cfg.get("jdbc_next") or datetime.fromisoformat(cfg["jdbc_next"])<=datetime.now(UTC)):
                    from . import hr
                    request=SimpleNamespace(app=app)
                    try:
                        if db.get_bind().dialect.name=="postgresql":
                            db.execute(text("SELECT pg_advisory_xact_lock(710301)"))
                        staged=hr.preview_sync(db,request,Response())
                        hr.confirm_sync(staged["id"],db,request,Response())
                        result="동기화 완료"
                    except Exception:
                        db.rollback()
                        result="동기화 보류 · JDBC 설정 또는 결과 확인"
                    r=state(db)
                    r.data={**r.data,"jdbc_result":result,"jdbc_next":(datetime.now(UTC)+timedelta(minutes=cfg["jdbc_minutes"])).isoformat()}
                    db.commit()
                if cfg.get("source") and cfg["source"]!=origin(app.state.connection):
                    continue
                if cfg.get("running") is not None or (cfg["enabled"] and due):
                    reserve(app)
                    perform(app,cfg.get("running") or [])
        except Exception:
            diagnostics.event("collection","RUNTIME","ERROR",state="FAIL")


def recover(app):
    # 단일 프로세스 기동 시점에만 전송 잠금을 불명확 상태로 바꾼다.
    from ...models import Dispatch
    from .reviews import record
    with Session(app.state.engine) as db:
        c.lock_db(db)
        environment = db.get(Control,"deployment")
        if environment and environment.data["environment"] != app.state.environment:
            raise RuntimeError("기존 DB와 실행 환경이 다릅니다. 별도 데이터 경로를 사용하세요.")
        if not environment:
            if app.state.environment!="mock" and db.scalar(select(Offense.id).filter_by(origin="mock").limit(1)):
                raise RuntimeError("Mock 탐지가 있는 DB를 검증 또는 운영 환경에서 사용할 수 없습니다.")
            db.add(Control(key="deployment",data={"environment":app.state.environment}))
        for item in db.scalars(select(Dispatch).filter_by(state="전송 확인 필요")):
            item.state="결과 불명확"
            item.result={**item.result,"state":item.state,"reason":"서버 중단 · SMTP 수락 여부 확인 필요"}
            root=db.get(Subject,item.subject_id)
            record(root,"서버 중단 · SMTP 결과 불명확",stage="전송 확인 필요")
        pending=list(db.scalars(select(CollectionRun.id).where(
            CollectionRun.status.in_(("pending","running"))).order_by(CollectionRun.created_at)))
        db.commit()
    return pending


def resume(app, stop, pending):
    for key in pending:
        with Session(app.state.engine) as db:
            job = db.get(CollectionRun,key)
            source = job.scope.get("source")
            mode = job.mode
            if mode=="real":
                job.reason="복구 대기 · 이전 QRadar 연결 정보를 다시 입력하세요."
                db.commit()
        if mode=="real" and source:
            while origin(app.state.connection)!=source:
                if stop.wait(2):
                    return
        if stop.is_set():
            return
        c.execute_run(app.state.engine,app.state.collection_lock,app.state.ariel_lock,key,app.state.connection,
                      getattr(app.state,"test_transport",None),app.state.qradar)
    scheduler(app,stop)


def install(app):
    from threading import Lock
    app.state.rc_busy=Event()
    app.state.rc_guard=Lock()
    stop=Event()
    def start():
        if not getattr(app.state,"fixture",False):
            pending = recover(app)
            Thread(target=resume,args=(app,stop,pending),daemon=True).start()
    app.router.add_event_handler("startup",start)
    app.router.add_event_handler("shutdown",stop.set)
    app.include_router(router,prefix="/api/v1")


@router.get("/versions/{key}")
def versions(key:int,db:DB):
    return require(db,Control,f"policy:{key}").data


@router.get("/export")
def export(db:DB):
    cfg=Schedule.model_validate(state(db).data)
    return {"version":1,"schedule":cfg.model_copy(update={"enabled":False,"jdbc_minutes":0}).model_dump(),
            "deadlines":{str(p.id):p.deadline_days for p in db.scalars(select(Policy))}}


class Transfer(BaseModel):
    version:int
    schedule:Schedule
    deadlines:dict[int,int]
    confirm:str=""


@router.post("/import")
def transfer(data:Transfer,db:DB,request:Request):
    from .mail import digest
    before=export(db)
    keys=set(int(k) for k in before["deadlines"])
    if data.version!=1 or not (set(data.deadlines)|set(data.schedule.policies))<=keys or any(
            not 0<=v<=3650 for v in data.deadlines.values()):
        raise HTTPException(409,"정책 식별자 또는 설정 범위 충돌")
    after=data.model_dump(exclude={"confirm"})
    after["schedule"].update(enabled=False,jdbc_minutes=0)
    check=digest([before,after])
    if not data.confirm:
        return {"before":before,"after":after,"confirm":check}
    if data.confirm!=check:
        raise HTTPException(409,"변경 내용을 다시 확인하세요.")
    configure(Schedule(**after["schedule"]),request,db)
    for key,value in data.deadlines.items():
        require(db,Policy,key).deadline_days=value
    return {"saved":True}


def backups():
    folder = diagnostics.folder().parent/"backups"
    return [{"file":f.name,"size":f.stat().st_size} for f in folder.glob("*.dump") if not f.is_symlink()]


@router.post("/backup")
def backup(request:Request, data:dict):
    import subprocess, hashlib
    cfg=request.app.state.settings
    folder=diagnostics.folder().parent/"backups"
    folder.mkdir(parents=True,exist_ok=True)
    if free()<1024 or folder.is_symlink():
        raise HTTPException(409,"백업 위치와 디스크 여유 공간을 확인하세요.")
    path=folder/(datetime.now(UTC).strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex+".dump")
    tool=shutil.which("pg_dump")
    if not tool:
        raise HTTPException(409,"PostgreSQL 컨테이너 또는 Portable의 백업 도구를 사용하세요.")
    try:
        env = {**os.environ,"PGPASSWORD":cfg.postgres_password}
        if tool == "/usr/local/bin/pg_dump":
            env["LD_LIBRARY_PATH"] = "/opt/pgdump/lib"
        subprocess.run([tool,"-Fc","-w","-h",cfg.postgres_host,"-p",str(cfg.postgres_port),"-U",cfg.postgres_user,
                       "-f",str(path),cfg.postgres_db],check=True,timeout=300,capture_output=True,
                       env=env)
        with path.open("rb") as f:
            checksum=hashlib.file_digest(f,"sha256").hexdigest()
        path.with_suffix(".sha256").write_text(checksum+"  "+path.name)
        return {"file":path.name,"sha256":checksum}
    except (subprocess.SubprocessError,OSError):
        raise HTTPException(409,"백업 실패 · 도구와 공간 확인") from None


class Retention(BaseModel):
    offense:int=Field(0,ge=0,le=36500)
    raw:int=Field(0,ge=0,le=36500)
    summary:int=Field(0,ge=0,le=36500)
    history:int=Field(0,ge=0,le=36500)
    attachments:int=Field(0,ge=0,le=36500)
    audit:int=Field(0,ge=0,le=36500)


@router.put("/retention")
def retention(data:Retention,db:DB):
    db.merge(Control(key="retention",data=data.model_dump()))
    return data.model_dump()


@router.get("/retention")
def candidates(db:DB):
    record=db.get(Control,"retention")
    cfg=record.data if record else Retention().model_dump()
    result={}
    for kind,days in cfg.items():
        if not days or kind=="audit":
            continue
        cutoff=datetime.now(UTC)-timedelta(days=days)
        result[kind]=list(db.scalars(select(Subject.id).where(Subject.progress=="소명 완료",
                        Subject.completed_at<cutoff,Subject.review_parent.is_(None)).limit(200)))
    return {"policy":cfg,"review_only":result,"automatic":False}


@router.get("/simulation/{key}")
def simulate(key:int,db:DB,request:Request):
    from .reviews import checked
    from ...roster import Directory
    from ...materials import build, bindings
    from ...classification import classify
    from ...summary import local_summary
    from ...aql import QueryError, row_scope, scope_matches_plan
    from ...collection import identify
    from .templates import subject_data
    offense=require(db,Offense,key)
    plans=classify(db,offense.event,offense.manual_policy_id)
    previews=[]
    with db.no_autoflush:
        for root in db.scalars(select(Subject).filter_by(offense_id=key)):
            plan=next((p for p in plans.plans if p["id"]==root.policy_id and p["service_id"]==root.config["service_id"]),None)
            if not plan:
                continue
            directory=Directory(db)
            item=subject_data(db,root.id,review=True,directory=directory)
            rows=[r.payload for r in item[3]]
            if any(identify(r,plan)!=(root.user_id,root.user_name) or
                   not scope_matches_plan(r,plan) for r in rows):
                raise HTTPException(409,"정책과 보존 원본의 범위가 다릅니다.")
            simulated=SimpleNamespace(id=root.id,config=plan,policy_id=root.policy_id,offense_id=key,
                                      user_id=root.user_id,user_name=root.user_name)
            simulated.review={"version":0,"templates":bindings(db,simulated)}
            if plan.get("summary_aql"):
                try:
                    if offense.origin == "mock":
                        summary = local_summary(plan,offense.event,rows,root.user_id)
                    else:
                        # Real 집계는 QRadar에서 수집한 원본과 당시 조건이 일치할 때만 재사용한다.
                        scope = ("aql", "summary_aql", "user_id_field", "sources", "pairs", "minutes", "query_mode")
                        summary = root.config.get("summary_result")
                        if not summary or root.config.get("summary_error") or any(
                                plan.get(k) != root.config.get(k) for k in scope):
                            raise HTTPException(409, "보존된 실제 Summary와 설정이 다릅니다. Ariel에서 다시 검증하세요.")
                    simulated.config={**plan,"summary_result":summary}
                except QueryError as exc:
                    raise HTTPException(422,str(exc)) from exc
            preview=build(simulated,[(simulated,*item[1:])],directory.profile(root.user_id,root.user_name),smtp.settings(request).mask)[0]
            previews.append({"user":root.user_id,"policy":plan["name"],"summary":preview["summary"],
                             "raw":rows[:20],"html":preview["html"],"excel":preview["excel"]})
    return {"status":plans.state,"reason":plans.reason,"previews":previews}
