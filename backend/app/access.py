"""인증·권한과 변경 감사. 인증 토큰은 프로세스 메모리에서만 유지한다."""
import shutil
import hashlib
import hmac
import os
import re
import secrets
import time
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import DB
from .models import Control, Audit

router = APIRouter(prefix="/api/v1/access")
actor = ContextVar("operator", default="로컬 담당자")
lock = Lock()
sessions = {}
failures = {}
cookie = "qrm_session"
roles = ("admin","operator","viewer")


def bootstrap():
    return Path(os.getenv("QRM_DATA","data"))/("setup-"+os.getenv("QRM_PROFILE","local")+".key")


def setup_required(db):
    return not db.scalar(select(Control.key).where(Control.key.like("account:%")).limit(1))


def hash_password(value, salt):
    return hashlib.scrypt(value.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=2,maxmem=67108864).hex()


class Credentials(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{2,48}$")
    password: SecretStr = Field(min_length=12,max_length=128)
    setup: SecretStr = SecretStr("")
    role: str = "viewer"


def check_account(name, role):
    if name in (".",".."):
        raise HTTPException(422, "사용할 수 없는 계정 ID입니다.")
    if role not in roles:
        raise HTTPException(422, "권한을 선택하세요.")
    if role == "admin" and name.casefold() in {"admin", "root", "qradar"}:
        raise HTTPException(422, "관리자 계정은 예약된 ID 대신 개인별 ID를 사용하세요.")


class SecurityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_password_length: int = Field(12, ge=12, le=64)
    require_complexity: bool = False
    idle_minutes: int = Field(30, ge=5, le=60)
    absolute_minutes: int = Field(30, ge=15, le=720)
    login_attempts: int = Field(8, ge=3, le=10)
    lockout_minutes: int = Field(5, ge=5, le=60)
    ntp_expected: str = Field("", max_length=253, pattern=r"^[A-Za-z0-9.:-]*$")


def security_policy(db):
    record = db.get(Control, "security:local")
    return SecurityPolicy.model_validate(record.data) if record else SecurityPolicy()


def validate_new_password(db, value):
    policy = security_policy(db)
    if len(value) < policy.min_password_length:
        raise HTTPException(422, f"신규 비밀번호 최소 {policy.min_password_length}자 필요")
    if policy.require_complexity and not all(re.search(p, value) for p in (r"[A-Z]", r"[a-z]", r"[0-9]", r"[^\w\s]")):
        raise HTTPException(422, "대문자·소문자·숫자·특수문자를 포함하세요.")


def add(db, data, role):
    check_account(data.name, role)
    validate_new_password(db, data.password.get_secret_value())
    key = "account:"+data.name
    if db.get(Control,key):
        raise HTTPException(409,"계정명 또는 권한을 확인하세요.")
    salt = secrets.token_hex(16)
    db.add(Control(key=key,data={"role":role,"salt":salt,"hash":hash_password(data.password.get_secret_value(),salt)}))


@router.get("/session")
def session(request: Request, response: Response, db: DB):
    response.headers["Cache-Control"]="no-store"
    if getattr(request.app.state,"fixture",False):
        return {"role":"fixture"}
    initial = setup_required(db)
    if initial:
        path = bootstrap()
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as out:
                out.write(secrets.token_urlsafe(32))
        except FileExistsError:
            pass
    return {"environment":request.app.state.environment,"initial":initial,"setup_file":bootstrap().name if initial else None,"name":request.state.name,"role":request.state.role}


@router.post("/login")
def login(data: Credentials, request: Request, response: Response, db: DB):
    request.state.login_attempted = data.name
    now = time.monotonic()
    ip = request.client.host
    policy = security_policy(db)
    # Rate-limit observed client IP and account identifier; no username existence check.
    failure_keys=(("ip",ip),("account",data.name.casefold()))
    with lock:
        for key in list(failures) if len(failures)>10000 else ():
            q=failures[key]
            if not q or now-q[-1]>=policy.lockout_minutes*60:
                failures.pop(key,None)
        queues=[failures.setdefault(key,deque()) for key in failure_keys]
        for queue in queues:
            while queue and now-queue[0] >= policy.lockout_minutes*60:
                queue.popleft()
        if any(len(queue)>=policy.login_attempts for queue in queues):
            raise HTTPException(429,f"로그인 시도 제한 · {policy.lockout_minutes}분 뒤 다시 시도하세요.")
        for queue in queues: queue.append(now)
    if setup_required(db):
        path = bootstrap()
        if not path.is_file() or not secrets.compare_digest(path.read_bytes(),data.setup.get_secret_value().encode()):
            raise HTTPException(403,"초기 설정 키를 확인하세요.")
        add(db,data,"admin")
        db.flush()
        path.unlink()
    user = db.get(Control,"account:"+data.name)
    salt = user.data["salt"] if user else "00"*16
    digest = hash_password(data.password.get_secret_value(),salt)
    if not user or not user.data.get("enabled",True) or not hmac.compare_digest(digest,user.data["hash"]):
        raise HTTPException(401,"로그인 정보를 확인하세요.")
    token = secrets.token_urlsafe(32)
    request.state.name = data.name
    policy = security_policy(db)
    idle = min(policy.idle_minutes, policy.absolute_minutes)*60
    absolute = policy.absolute_minutes*60
    now = time.monotonic()
    with lock:
        for key in failure_keys: failures.pop(key,None)
        sessions[token]=(data.name,user.data["role"],now+idle,user.data.get("version",0),now+absolute,idle)
    response.set_cookie(cookie,token,httponly=True,samesite="strict",secure=os.getenv("QRM_HTTPS")=="1",max_age=absolute,path="/api")
    return {"role":user.data["role"]}


@router.get("/users")
def accounts(db: DB):
    return [{"name":r.key.removeprefix("account:"), "role":r.data["role"],
             "enabled":r.data.get("enabled",True), "version":r.data.get("version",0)} for r in
            db.scalars(select(Control).where(Control.key.like("account:%")).order_by(Control.key))]


@router.post("/users")
def users(data: Credentials, db: DB, request:Request):
    add(db,data,data.role)
    request.state.account_change={"after":{"role":data.role,"enabled":True}}
    return {"role":data.role}


class AccountEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    enabled: bool
    version: int = Field(ge=0)
    password: SecretStr | None = Field(None,min_length=12,max_length=128)


@router.put("/users/{name}")
def edit_account(name: str, data: AccountEdit, request: Request, db: DB):
    if name == getattr(request.state,"name",None):
        raise HTTPException(409, "현재 로그인한 계정의 권한과 상태는 다른 관리자가 변경해야 합니다.")
    check_account(name,data.role)
    row = db.get(Control, "account:"+name, with_for_update=True)
    if not row:
        raise HTTPException(404, "계정을 찾을 수 없습니다.")
    previous = row.data
    if data.version != previous.get("version",0):
        raise HTTPException(409, "다른 관리자가 변경했습니다. 목록을 다시 확인하세요.")
    changes = {"role":data.role, "enabled":data.enabled, "version":data.version+1}
    if data.password is not None:
        validate_new_password(db, data.password.get_secret_value())
        salt = secrets.token_hex(16)
        changes.update(salt=salt,hash=hash_password(data.password.get_secret_value(),salt))
    row.data = {**previous, **changes}
    request.state.account_change = {
        "before":{"role":previous["role"],"enabled":previous.get("enabled",True)},
        "after":{"role":data.role,"enabled":data.enabled},
        "password_reset":data.password is not None,
    }
    with lock:
        for key in [key for key,info in sessions.items() if info[0]==name]:
            sessions.pop(key,None)
    return {"version":changes["version"]}


@router.post("/logout")
def logout(request: Request, response: Response):
    with lock:
        sessions.pop(request.cookies.get(cookie),None)
    response.delete_cookie(cookie,path="/api")
    return {"ok":True}


def authorized(role, path, write):
    if role=="admin" or path=="access/logout":
        return True
    if role=="viewer":
        return not write and path in ("services","rules","subjects/stats","collection/status","policies")
    if role!="operator":
        return False
    if not write:
        return path not in ("ops","access","hr","integration","diagnostics") and not path.startswith(("access/","ops/","hr/","diagnostics/","integration/"))
    return (path.startswith("reviews/") or path in ("collection/preview","collection/runs","mail/batch")
            or bool(re.fullmatch(r"mail/[0-9]+/(approve|cancel|send)",path)))


async def protect(request, call_next):
    path = request.url.path
    if not path.startswith("/api/v1/") or path=="/api/v1/health" or getattr(request.app.state,"fixture",False):
        return await call_next(request)
    path = path[len("/api/v1/"):].rstrip("/")
    write = request.method!="GET"
    token = request.cookies.get(cookie,"")
    with lock:
        now = time.monotonic()
        for old in [k for k,v in sessions.items() if v[2]<=now or v[4]<=now]:
            del sessions[old]
        name,role,_,version,_,_ = sessions.get(token,("","",0,0,0,0))
    if name:
        with Session(request.app.state.engine) as db:
            account = db.get(Control,"account:"+name)
            if (not account or not account.data.get("enabled",True) or account.data["role"]!=role
                    or account.data.get("version",0)!=version):
                name,role = "",""
                with lock:
                    sessions.pop(token,None)
    request.state.name,request.state.role = name,role
    marker = actor.set(name or "anonymous")
    try:
        if write and (request.headers.get("x-qrm")!="1" or request.headers.get("sec-fetch-site") not in (None,"none","same-origin")):
            response = JSONResponse({"detail":"요청 출처를 확인하세요."},403)
        elif path not in ("access/login","access/session") and not authorized(role,path,write):
            response = JSONResponse({"detail":"로그인 또는 접근 권한을 확인하세요."},403 if role else 401)
        elif write and path.startswith(("collection/","offenses/","mail/","hr/")) and path!="mail/stop" and shutil.disk_usage(bootstrap().parent).free<512*1024**2:
            response = JSONResponse({"detail":"디스크 여유 공간 부족 · 작업 중단"},507)
        else:
            if name:
                with lock:
                    info = sessions.get(token)
                    if info:
                        sessions[token] = (*info[:2], min(time.monotonic()+info[5],info[4]), *info[3:])
            response = await call_next(request)
        protected_read = re.fullmatch(r"(?:reviews/\d+(?:/materials|/excel|/excel-settings|/evidence/\d+)?|mail/\d+/archive/\d+|offenses/\d+(?:/subjects/\d+)?|rc2/audit-export)", path)
        if write or (name and (protected_read or response.status_code == 403)):
            with Session(request.app.state.engine) as db, db.begin():
                route = request.scope.get("route")
                from .diagnostics import TRACE
                target={k:str(v) for k,v in request.path_params.items() if str(v).isdigit()}
                if getattr(request.state,"login_attempted",None):
                    target["account"]=request.state.login_attempted
                db.add(Audit(data={"time":datetime.now(timezone.utc).isoformat(),"actor":request.state.name or "anonymous",
                    "client_ip":request.client.host if request.client else "", "trace_id":TRACE.get(),
                    "method":request.method,"route":getattr(route,"path","denied"),
                    "target":target,
                    "status":response.status_code,**getattr(request.state,"account_change",{})}))
        response.headers["Cache-Control"]="no-store"
        return response
    finally:
        actor.reset(marker)
