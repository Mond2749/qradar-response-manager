"""검토 건별 최종 확인, 승인본 보관과 단일 발송."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import select, update

from ... import diagnostics, smtp
from ...database import DB, require
from ...materials import build
from ...models import Subject, Dispatch
from ...roster import Directory
from .progress import Change, Target, update_progress
from .reviews import checked, compose, stage, record
from .templates import workbook_bytes

router = APIRouter(prefix="/mail", tags=["SMTP"])


def now():
    return datetime.now(timezone.utc).isoformat()


@router.get("/settings")
def configuration(request: Request):
    return smtp.settings(request).model_dump(exclude={"password", "revision"})


@router.put("/settings")
def configure(request: Request, data: smtp.Server, db: DB):
    previous = smtp.settings(request)
    cfg = smtp.Settings(**data.model_dump(), sender=previous.sender, display=previous.display)
    for value in [*cfg.tests,*cfg.required_addresses,*cfg.policy_senders.values()]:
        smtp.address(value)
    if cfg.host not in ("127.0.0.1","localhost","") and (
            request.app.state.environment!="production" or request.app.state.connection.mode != "real"):
        raise HTTPException(403, "Mock에서는 로컬 Mailpit만 허용됩니다.")
    if cfg.host or cfg.enabled:
        smtp.validate(cfg)
    request.app.state.smtp = cfg
    return configuration(request)


class Address(BaseModel):
    email: str
    display: str = ""


@router.put("/sender")
def sender(request: Request, data: Address, db: DB):
    if any(c in data.display for c in "\r\n") or len(data.display)>80:
        raise HTTPException(422, "발신자 표시 이름을 확인하세요.")
    request.app.state.smtp = smtp.settings(request).model_copy(
        update={"display":data.display, "sender":smtp.address(data.email), "revision":uuid4().hex})
    return configuration(request)


@router.post("/connect")
def connect(request: Request, data: dict):
    cfg=smtp.settings(request)
    if cfg.host not in ("127.0.0.1","localhost","") and request.app.state.connection.mode!="real":
        raise HTTPException(403,"Mock에서는 로컬 Mailpit만 허용됩니다.")
    return smtp.deliver(cfg)


@router.post("/test")
def test(request: Request, data: Address):
    cfg = smtp.settings(request)
    smtp.validate(cfg, sending=True)
    if data.email not in cfg.tests:
        raise HTTPException(403, "승인된 테스트 주소만 사용하세요.")
    if cfg.host not in ("localhost","127.0.0.1") and request.app.state.connection.mode != "real":
        raise HTTPException(403, "Mock 발송 제한")
    return smtp.deliver(cfg, {"recipient":smtp.address(data.email), "cc":"",
                        "subject":"SMTP 테스트", "html":"<p>QRadar Response Manager SMTP 테스트</p>"})


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def for_policy(request, root):
    cfg=smtp.settings(request)
    return cfg.model_copy(update={"sender":cfg.policy_senders.get(root.policy_id,cfg.sender)})


def preview(request, root, inputs, profile):
    cfg = for_policy(request,root)
    result, excel, rows = build(root, inputs, profile, cfg.mask)
    result["sender"] = (cfg.display+" "+cfg.sender).strip()
    result["server"] = f"{cfg.host}:{cfg.port}" if cfg.host else ""
    result["fingerprint"] = digest([{k:v for k,v in result.items() if k != "version"}, cfg.revision,
                                    excel.options, excel.columns, rows, profile,
                                    [[s.id, s.policy_id, s.user_id, s.offense_id, email] for s,_,email,*_ in inputs]])
    return result, excel, rows


def validate(request, root, inputs, profile, fingerprint):
    cfg = for_policy(request,root)
    smtp.validate(cfg, sending=True)
    result, excel, rows = preview(request, root, inputs, profile)
    if result["fingerprint"] != fingerprint:
        raise HTTPException(409, "자료 또는 SMTP 설정이 변경되었습니다. 다시 확인하세요.")
    if result["missing"] or not result["subject"].strip() or any(
            token in result[field] for field in ("subject", "html") for token in ("{{", "}}")):
        raise HTTPException(422, "필수 변수, 제목 또는 미치환 문구를 확인하세요.")
    for subject, offense, _, raw_rows, *_ in inputs:
        config = subject.config
        if (config.get("summary_error") or config.get("incomplete") or
                len(raw_rows) != config.get("raw_count", len(raw_rows)) or
                len(config.get("summary_result", [])) != config.get("summary_count", len(config.get("summary_result", [])))):
            raise HTTPException(409, "불완전한 Raw 또는 Summary 자료는 발송할 수 없습니다.")
        for col in excel.columns:
            field = col["variable"]
            if (field.startswith("log.") and root.review.get("templates",{}).get("excel",{}).get("id")
                    and any(field[4:] not in r.payload for r in raw_rows)):
                raise HTTPException(409, "선택한 Excel 필드가 일부 행에 없습니다.")
    smtp.check_domains(cfg, result)
    from ...collection import origin
    if cfg.host not in ("localhost","127.0.0.1") and (
            request.app.state.environment!="production" or request.app.state.connection.mode != "real"
            or any(o.origin != origin(request.app.state.connection) for _,o,*_ in inputs)):
        raise HTTPException(403, "Mock 자료는 로컬 Mailpit으로만 보낼 수 있습니다.")
    primary = result["recipient"].split(",")[0].strip()
    if any(x.strip() not in cfg.required_addresses for x in result["recipient"].split(",")[1:]):
        raise HTTPException(403, "추가 필수 수신자는 별도 허용 주소만 가능합니다.")
    if any(not email or email.casefold() != primary.casefold()
           or s.email != email or s.status != "정상" for s,_,email,*_ in inputs):
        raise HTTPException(409, "현재 명단의 대상자 이메일과 수신자가 일치해야 합니다.")
    if {s.offense_id for s,*_ in inputs} != {item["Offense"] for item in result["summary"]}:
        raise HTTPException(409, "미배정 Summary 결과가 있습니다.")
    return result, excel, rows


class Approval(BaseModel):
    version: int
    fingerprint: str


@router.post("/{key}/approve")
def approve(key: int, data: Approval, request: Request, db: DB):
    root, inputs, profile = compose(db, key, data.version)
    result, excel, rows = validate(request, root, inputs, profile, data.fingerprint)
    filename, content = workbook_bytes(excel, rows, f"case-{key}.xlsx")
    if len(content) > smtp.settings(request).max_mb * 1024**2:
        raise HTTPException(422, "첨부 용량 제한 초과")
    mail = {k:result[k] for k in ("recipient","cc","sender","subject","html","server","templates")}
    mail["filename"] = filename
    record(root, "최종 메일 및 첨부 승인", stage="발송 대기")
    snapshot = {"round":root.review.get("round",1), "mail":mail, "approved":now(), "fingerprint":data.fingerprint,
                "hash":digest([key, mail, sha256(content).hexdigest()])}
    db.add(Dispatch(subject_id=key, version=root.review["version"], state="승인", snapshot=snapshot, attachment=content))
    return {"version":root.review["version"]}


def verified_attachment(item):
    content = item.attachment
    if item.snapshot["hash"] != digest([item.subject_id, item.snapshot["mail"], sha256(content).hexdigest()]):
        raise HTTPException(409, "승인 자료 무결성 오류")
    return content


@router.get("/{key}/archive/{dispatch}")
def archive(key: int, dispatch: int, db: DB):
    item = require(db, Dispatch, dispatch)
    if item.subject_id != key:
        raise HTTPException(404)
    return Response(verified_attachment(item), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control":"no-store", "Content-Disposition":"attachment"})


class Version(BaseModel):
    version: int


def claim(db, key, version, state):
    root = require(db, Subject, key)
    group, inputs, profile = checked(db, root, Directory(db))
    if stage(group) != "발송 대기" or root.review["version"] != version:
        raise HTTPException(409, "승인 상태를 다시 확인하세요.")
    item = db.scalar(select(Dispatch).filter_by(subject_id=key, version=version))
    if not item or db.execute(update(Dispatch).where(Dispatch.id == item.id, Dispatch.state == "승인")
                              .values(state=state)).rowcount != 1:
        raise HTTPException(409, "이미 처리된 승인입니다.")
    return root, group, inputs, profile, item


@router.post("/{key}/cancel")
def cancel(key: int, data: Version, db: DB):
    root, *_ = claim(db, key, data.version, "승인 취소")
    record(root, "승인 취소 · 수정 후 재승인 필요", stage="메일 작성")
    return {"stage":"메일 작성"}


@router.post("/{key}/send")
def send(key: int, data: Version, request: Request, db: DB):
    root, group, inputs, profile, item = claim(db, key, data.version, "전송 확인 필요")
    cfg = for_policy(request,root)
    validate(request, root, inputs, profile, item.snapshot["fingerprint"])
    from time import monotonic
    with request.app.state.rc_guard:
        stamps=[s for s in getattr(request.app.state,"send_times",[]) if monotonic()-s<60]
        if len(stamps)>=cfg.max_batch:
            raise HTTPException(429,"1분 발송 상한을 초과했습니다.")
        request.app.state.send_times=[*stamps,monotonic()]
    content = verified_attachment(item)
    # 네트워크 호출 전 영구 잠금. 프로세스 중단 시에도 같은 승인본은 재전송할 수 없다.
    item.result = {"trace":diagnostics.TRACE.get(), "time":now(), "local":cfg.host in ("localhost","127.0.0.1")}
    record(root, "SMTP 전송 시작", stage="전송 확인 필요")
    db.commit()
    try:
        result = (smtp.deliver(cfg, item.snapshot["mail"], content) if smtp.settings(request).revision==cfg.revision
                  else {"state":"실패","reason":"설정 변경 또는 긴급 정지"})
    except Exception:
        result = {"state":"결과 불명확","reason":"전송 예외 · 서버 로그 확인 필요"}
    item.state = result["state"]
    item.result = {**result, "trace":diagnostics.TRACE.get(), "local":cfg.host in ("localhost","127.0.0.1"), "time":now()}
    changes = {"stage":"전송 확인 필요"}
    if item.state in ("수락", "부분 수락"):
        changes = {"stage":"소명 진행","first_sent":root.review.get("first_sent",item.result["time"]), "sent":item.result["time"]}
        update_progress(Change(targets=[Target(id=r.id, version=r.progress_version) for r in group],
                               progress="소명 진행 중", reason="SMTP " + item.state), db, managed=True)
        for row in group:
            row.requested_at = datetime.fromisoformat(changes["sent"])
    elif item.state == "실패":
        changes["stage"] = "메일 작성"
    record(root, "SMTP " + item.state, **changes)
    return {"state":item.state, "stage":changes["stage"]}


@router.post("/stop")
def stop(request: Request, data: dict):
    request.app.state.smtp = smtp.settings(request).model_copy(update={"enabled":False, "revision":uuid4().hex})
    return {"state":"신규 발송 중지"}


class Selected(Approval):
    id:int


@router.post("/batch")
def batch(data:list[Selected],request:Request,db:DB):
    if not 1<=len(data)<=min(smtp.settings(request).max_batch,20) or len(set(i.id for i in data))!=len(data):
        raise HTTPException(422,"선택 상한 또는 중복을 확인하세요.")
    return [approve(i.id,i,request,db) for i in data]


class Resolution(Version):
    reason:str


@router.post("/{key}/resolve")
def resolve(key:int,data:Resolution,db:DB):
    root=require(db,Subject,key)
    item=db.scalar(select(Dispatch).filter_by(subject_id=key).order_by(Dispatch.id.desc()).limit(1))
    if (not item or item.state!="결과 불명확" or root.review["version"]!=data.version
            or root.review.get("stage")!="전송 확인 필요" or not data.reason.strip()):
        raise HTTPException(409,"전송 결과와 확인 근거를 점검하세요.")
    record(root,"관리자 미수락 확인 · "+data.reason[:1000],stage="메일 작성")
    return {"stage":"메일 작성"}


class Recipients(BaseModel):
    domains:list[str]
    required_addresses:list[str]
    tests:list[str]


@router.put("/recipients")
def recipients(request:Request, data:Recipients, db:DB):
    cfg=smtp.settings(request)
    for value in [*data.tests,*data.required_addresses]:
        smtp.address(value)
    if len(data.tests)>50 or len(data.required_addresses)>50 or len(data.domains)>100:
        raise HTTPException(422,"허용 목록 길이를 확인하세요.")
    if cfg.host and cfg.host not in ("127.0.0.1","localhost") and not data.domains:
        raise HTTPException(422,"SMTP 허용 도메인이 필요합니다.")
    request.app.state.smtp=cfg.model_copy(update={**data.model_dump(),"revision":uuid4().hex})
    return configuration(request)


@router.get("/history")
def history(db:DB, offset:int=0):
    rows=db.scalars(select(Dispatch).where(Dispatch.state.notin_(("승인","승인 취소")))
                    .order_by(Dispatch.id.desc()).offset(max(0,offset)).limit(51))
    return [{"id":d.id,"case":d.subject_id,"state":d.state,"time":d.result.get("time"),
             "subject":d.snapshot["mail"]["subject"],"recipient":d.snapshot["mail"]["recipient"],
             "trace":d.result.get("trace"),"local":d.result.get("local")} for d in rows]
