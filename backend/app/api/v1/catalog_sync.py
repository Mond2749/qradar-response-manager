"""관리자가 지정한 연결의 목록만 동기화한다. Offense 수집과 메일 발송은 수행하지 않는다."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ...collection import origin
from ...database import DB
from ...models import Audit, Control
from ...access import actor

UTC=timezone.utc
KEY="catalog:schedule"
HISTORY="catalog:history"


def now():
    return datetime.now(UTC)


def record_run(db, kind, state, report=None, *, who=None):
    row=db.get(Control,HISTORY) or Control(key=HISTORY,data={})
    item={"kind":kind,"status":state,"at":now().isoformat(),"actor":who or actor.get(),**(report or {})}
    row.data={**row.data,"runs":([item]+row.data.get("runs",[]))[:30]}
    db.add(row)


class CatalogSchedule(BaseModel):
    enabled: bool=False
    minutes: int=Field(1440,ge=60,le=10080)
    sources: bool=True
    rules: bool=True


def view(db, state):
    config=db.get(Control,KEY)
    history=db.get(Control,HISTORY)
    data=config.data if config else CatalogSchedule().model_dump()
    bound=db.get(Control,"catalog:origin")
    ready=state.connection.mode=="real" and state.connection.verify_ssl and state.empty_profile and bool(state.connection.base_url and state.connection.version and state.connection.token.get_secret_value())
    source=origin(state.connection)
    source_match=(not bound or bound.data.get("source")==source) and (not data.get("enabled") or data.get("source")==source)
    return {**{k:v for k,v in data.items() if k!="source"}, "connection_ready":ready,
            "source_match":source_match,
            "runs":(history.data.get("runs",[]) if history else [])}


def configure(data:CatalogSchedule, db, state):
    if data.enabled:
        if not (data.sources or data.rules):
            raise HTTPException(422,"동기화 대상을 선택하세요.")
        if not view(db,state)["connection_ready"] or not view(db,state)["source_match"]:
            raise HTTPException(409,"동일한 Real QRadar 연결과 SEC 토큰을 먼저 설정하세요.")
    row=db.get(Control,KEY) or Control(key=KEY,data={})
    row.data={**data.model_dump(),"source":origin(state.connection) if data.enabled else None,
              "next_at":(now()+timedelta(minutes=data.minutes)).isoformat() if data.enabled else None}
    db.add(row)
    return {"saved":True, **data.model_dump(), "next_at":row.data["next_at"]}


def tick(app):
    """Existing single-process scheduler calls this; separate DB transaction per run."""
    state=app.state
    with Session(state.engine) as db:
        row=db.get(Control,KEY)
        if not row or not row.data.get("enabled") or datetime.fromisoformat(row.data["next_at"])>now():
            return
        if db.get_bind().dialect.name=="postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(710301)"))
            db.refresh(row)
        cfg=dict(row.data)
        if not cfg.get("enabled") or datetime.fromisoformat(cfg["next_at"])>now():
            return
        options=state.connection
        outcome=200
        if cfg.get("source")!=origin(options) or not view(db,state)["connection_ready"] or not view(db,state)["source_match"]:
            outcome=409
            record_run(db,"schedule","보류",{"reason":"동일한 Real 연결과 SEC 토큰 설정 필요"},who="scheduler")
        else:
            from .settings import synchronize
            token=actor.set("scheduler")
            try:
                # Both independent catalogs are fetched and validated before their individual insert.
                # Nested transactions prevent a failed catalog from overwriting prior results.
                for kind in ("sources","rules"):
                    if not cfg.get(kind): continue
                    if state.connection is not options:
                        outcome=409
                        record_run(db,kind,"보류",{"reason":"연동 설정 변경"},who="scheduler")
                        break
                    try:
                        with db.begin_nested():
                            synchronize(kind,db,SimpleNamespace(app=app))
                    except Exception:
                        outcome=502
                        record_run(db,kind,"실패",{"reason":"QRadar 응답/연결 또는 DB 확인 필요"},who="scheduler")
            finally:
                actor.reset(token)
        row.data={**cfg,"next_at":(now()+timedelta(minutes=cfg["minutes"])).isoformat()}
        db.add(Audit(data={"time":now().isoformat(),"actor":"scheduler","method":"JOB","route":"catalog/sync","status":outcome}))
        db.commit()
