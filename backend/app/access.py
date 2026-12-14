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


def add(db, data, role):
    check_account(data.name, role)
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
    now = time.monotonic()
    ip = request.client.host
    with lock:
        queue = failures.setdefault(ip,deque(maxlen=8))
        if len(queue)==8 and now-queue[0]<300:
            raise HTTPException(429,"로그인 시도 제한 · 5분 뒤 다시 시도하세요.")
        queue.append(now)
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
    with lock:
        queue.clear()
        sessions[token]=(data.name,user.data["role"],now+1800,user.data.get("version",0))
    response.set_cookie(cookie,token,httponly=True,samesite="strict",secure=os.getenv("QRM_HTTPS")=="1",max_age=1800,path="/api")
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
        for old in [k for k,v in sessions.items() if v[2]<=now]:
            del sessions[old]
        name,role,_,version = sessions.get(token,("","",0,0))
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
            response = await call_next(request)
        protected_read = re.fullmatch(r"(?:reviews/\d+(?:/materials|/excel|/evidence/\d+)?|mail/\d+/archive/\d+|offenses/\d+(?:/subjects/\d+)?)", path)
        if write or (name and (protected_read or response.status_code == 403)):
            with Session(request.app.state.engine) as db, db.begin():
                route = request.scope.get("route")
                db.add(Audit(data={"time":datetime.now(timezone.utc).isoformat(),"actor":request.state.name or "anonymous",
                    "method":request.method,"route":getattr(route,"path","denied"),
                    "target":{k:str(v) for k,v in request.path_params.items() if str(v).isdigit()},
                    "status":response.status_code,**getattr(request.state,"account_change",{})}))
        response.headers["Cache-Control"]="no-store"
        return response
    finally:
        actor.reset(marker)
