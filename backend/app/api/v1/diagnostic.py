"""로컬 진단 채널. 조회로 외부 통신을 시작하지 않는다."""
import os
import shutil
from time import monotonic
from urllib.parse import urlsplit
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ... import diagnostics as log


def local(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    loop = ("127.0.0.1", "localhost", "::1")
    try:
        allowed = (request.url.hostname in loop and
                   (not request.headers.get("origin") or urlsplit(request.headers["origin"]).hostname in loop))
    except ValueError:
        allowed = False
    # Compose는 호스트 루프백에만 게시하며 컨테이너에서는 브리지 주소로 보인다.
    if os.getenv("QRM_HTTPS")=="1" and getattr(request.state,"role",None)=="admin":
        return
    if (not allowed or not request.client or request.headers.get("sec-fetch-site")=="cross-site" or
            (request.client.host not in loop and os.getenv("QRM_LOOPBACK_COMPOSE") != "1")):
        raise HTTPException(403, "로컬 콘솔에서만 사용할 수 있습니다.")


router = APIRouter(prefix="/diagnostics", dependencies=[Depends(local)], tags=["시스템 진단"])


async def trace(request: Request, call_next):
    token = log.TRACE.set(log.new_id())
    started = monotonic()
    try:
        try:
            response = await call_next(request)
        except Exception as exc:
            db = isinstance(exc,SQLAlchemyError)
            log.event("postgresql" if db else "backend", "DB_ERROR" if db else "RUNTIME","ERROR", exc=exc)
            from ...core.errors import logger
            logger.error("처리 오류 type=%s",type(exc).__name__)
            response = JSONResponse({"detail":"서버 내부 오류가 발생했습니다."},status_code=500)
        response.headers["X-Request-ID"] = log.TRACE.get()
        path = request.url.path.split("/")
        area = path[3] if path[1:3]==["api","v1"] and len(path)>3 else ""
        level = "ERROR" if response.status_code>=400 else "DEBUG" if area in ("health","diagnostics") else "INFO"
        module = "frontend" if not area else "backend"
        details = dict(area=area, status=response.status_code, method=request.method,
                       elapsed_ms=round(1000*(monotonic()-started)))
        log.event(module,"HTTP",level,**details)
        if area in ("subjects","offenses","employees","policies","services") and request.method!="GET":
            log.event("workflow","HTTP",level,**details)
        return response
    finally:
        log.TRACE.reset(token)


class BrowserEvent(BaseModel):
    code: Literal["CLIENT","ASSET","FETCH","WEB"]


@router.post("/browser")
def browser(item: BrowserEvent):
    log.event("frontend", item.code, "INFO" if item.code=="WEB" else "ERROR")
    return {"ok": True}


@router.get("/status")
def status(request: Request):
    state = request.app.state
    checks = {"Backend":"실행 중","프로그램 버전":log.VERSION, "연동 모드":state.connection.mode.upper()}
    if state.connection.mode=="mock":
        checks["연동 모드"]="MOCK · 모의 응답"
    try:
        with state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["PostgreSQL"]="연결 성공"
    except SQLAlchemyError as exc:
        checks["PostgreSQL"]="연결 실패 · DB_ERROR"
        log.event("postgresql","DB_ERROR","ERROR",exc=exc)
    for label in ("TCP 443","HTTPS 인증서","API 인증","API 버전","Ariel Search"):
        checks[label] = state.last_checks.get(label, "점검 전")
    try:
        checks["디스크 여유"] = f"{shutil.disk_usage(log.folder()).free/2**30:.1f} GiB"
    except OSError:
        checks["디스크 여유"] = "로그 경로 확인 필요"
    last = log.recent("error",maximum=1)
    checks["최근 오류"] = last[0]["time"] if last else "없음"
    return {"checks":checks,"files":log.MODULES}


@router.get("/logs")
def logs(file: str, level: str="", start: AwareDatetime | None=None, end: AwareDatetime | None=None,
         q: str=Query("",max_length=100)):
    if file not in log.MODULES or (level and level not in log.LEVELS) or (start and end and start>end):
        raise HTTPException(422,"로그 파일, 레벨 또는 기간을 확인하세요.")
    return log.recent(file,level=level,start=start,end=end,query=q)
