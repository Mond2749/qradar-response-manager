"""대상자별 검토 묶음. 수집 당시 식별값과 로그는 수정하지 않는다."""
import re
import os
import hashlib
from datetime import timedelta, date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from ...database import DB, require
from ...models import Offense, Subject, Control
from ...roster import Directory
from .progress import KST, Change, Target, update_progress, current_actor
from .templates import SafeHTML, check_variables, subject_data, workbook_response, raw_department, TemplateColumn, default_template, FIELD
from ...materials import bindings, build, version_label, summaries_for

router = APIRouter(prefix="/reviews", tags=["소명 검토"])


def dispatches(db, root):
    from ...models import Dispatch
    return [{"round":d.snapshot.get("round",1), "id": d.id, "state": d.state, "result": d.result, "mail": d.snapshot["mail"],
             "approved": d.snapshot["approved"]} for d in db.scalars(
        select(Dispatch).filter_by(subject_id=root.id).order_by(Dispatch.id.desc()))]


def identity(row):
    return (row.config.get("service_id"), row.policy_id, row.user_id, row.user_name)


def members(db, root):
    if root.review_parent or not all(identity(root)):
        raise HTTPException(409, "검토 대표 건과 식별 정보를 확인하세요.")
    source = require(db, Offense, root.offense_id).origin
    group = [root, *db.scalars(select(Subject).filter_by(review_parent=root.id).order_by(Subject.id))]
    for row in group:
        if (require(db, Offense, row.offense_id).origin != source or identity(row) != identity(root) or row.config.get("id", row.policy_id) != row.policy_id
                or require(db, Offense, row.offense_id).status != "수집 완료"):
            raise HTTPException(409, "연결된 탐지 건의 정책 또는 대상자가 변경되었습니다.")
    return group


def stage(group):
    if any(row.progress == "소명 제외" for row in group):
        return "제외"
    if group[0].review.get("stage"):
        return group[0].review["stage"]
    if all(row.progress=="소명 완료" for row in group):
        return "소명 완료"
    if any(row.progress != "소명 대기" for row in group):
        return "기존 처리"
    return "검토 대기"


def record(row, action, **changes):
    event = {"time": datetime.now(timezone.utc).isoformat(), "actor": current_actor(), "action": action}
    event["changes"] = {k:{"before":row.review.get(k),"after":value} for k,value in changes.items()
                        if k in ("stage","owner","memo","replied","completed","result","sent")}
    row.review = {**row.review, **changes, "version": row.review.get("version", 0) + 1,
                  "history": [*row.review.get("history", []), event]}


def checked(db, root, directory):
    group = members(db, root)
    inputs = [subject_data(db, row.id, review=True, directory=directory) for row in group]
    profile = directory.profile(root.user_id, root.user_name)
    dept = raw_department([(s, rows) for s, _, _, rows, _, _ in inputs])
    if len(dept["candidates"]) == 1:
        profile["department"] = dept["candidates"][0]
    elif dept["conflict"]:
        profile["department"] = ""
    profile = {**profile, **root.review.get("profile", {})}
    profile.pop("position", None)
    return group, inputs, profile


def describe(db, root, group):
    return {"owner":root.review.get("owner",""), "memo":root.review.get("memo",""),
            "additional":root.review.get("additional",False), "first_sent":root.review.get("first_sent"),
            "deadline":root.review.get("draft",{}).get("deadline",""),
            "detected": [require(db, Offense, r.offense_id).detected_at for r in group],
            "sent": root.review.get("sent"), "replied": root.review.get("replied"),
            "completed": root.review.get("completed") or root.completed_at,
            "id": root.id, "version": root.review.get("version", 0),
            "stage": stage(group), "policy": root.config.get("name"), "service": root.config.get("service"),
            "user_id": root.user_id, "user_name": root.review.get("profile", {}).get("user_name", root.user_name),
            "offenses": [row.offense_id for row in group], "mapping": root.status,
            "progress":root.progress, "exclusion_reason":root.exclusion_reason}


@router.get("")
def queue(db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    rows = []
    for root in db.scalars(select(Subject).join(Offense).where(
            Subject.review_parent.is_(None), Offense.status == "수집 완료").order_by(Subject.id.desc())):
        try:
            group = members(db, root)
        except HTTPException:
            continue
        rows.append(describe(db, root, group))
    return rows


@router.get("/{key}")
def detail(key: int, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    root = require(db, Subject, key)
    group, inputs, profile = checked(db, root, Directory(db))
    return {**describe(db, root, group), "profile": profile, "history": root.review.get("history", []),
            "response": root.response_text, "comment": root.review_comment, "result":root.review.get("result",""),
            "dispatches": dispatches(db, root),
            "evidence_enabled": os.getenv("QRM_REPLY_EVIDENCE")=="1",
            "evidence":root.review.get("evidence",[]),
            "department_mapping": {**raw_department([(s, rows) for s, _, _, rows, _, _ in inputs]),
                                   "manual": "department" in root.review.get("profile", {})},
            "detected_count": sum(len(rows) for _, _, _, rows, _, _ in inputs),
            "summary_errors":[s.config.get("summary_error") or "대상자별 집계 결과가 없습니다."
                              for s,*_ in inputs if s.config.get("summary_aql") and s.config.get("summary_result")==[]],
            "summary": summaries_for(inputs),
            "scope_comparison":[{"offense_id":s.offense_id,**s.config["scope_stats"]} for s,*_ in inputs if s.config.get("scope_stats")],
            "detections": [{"id": offense.id, "description": offense.description,
                            "detected_at": offense.detected_at, "rows": [{k:v for k,v in r.payload.items() if k != "_qrm_verified_scope"} for r in rows]}
                           for _, offense, _, rows, _, _ in inputs]}


class Decision(BaseModel):
    targets: list[Target] = Field(min_length=1, max_length=100)
    action: Literal["merge", "request", "exclude", "complete"]
    result: str = Field("",max_length=200)
    reason: str = Field("", max_length=1000)


@router.post("/decide")
def decide(data: Decision, db: DB):
    directory = Directory(db)
    roots, linked = [], []
    sources = {}
    for target in data.targets:
        root = require(db, Subject, target.id)
        group, inputs, _ = checked(db, root, directory)
        sources[root.id] = inputs
        if (root in roots or target.version != root.review.get("version", 0)
                or stage(group) != "검토 대기"):
            raise HTTPException(409, "변경되었거나 중복된 건입니다. 검토 목록을 갱신하세요.")
        roots.append(root)
        linked.extend(group)
    if data.action == "merge":
        first = roots[0]
        origins = {require(db, Offense, row.offense_id).origin for row in linked}
        if len(origins)!=1 or len(roots) < 2 or any(identity(row) != identity(first) for row in roots):
            raise HTTPException(409, "같은 시스템·정책·대상자의 대기 건만 묶을 수 있습니다.")
        if any(row.config.get("query_mode")=="policy_user" for row in linked):
            if not all(row.config.get("scope_stats") for row in linked):
                raise HTTPException(409,"Offense 기준 소명과 정책 전체 조회 소명은 별도로 관리하세요.")
            periods=sorted((row.config["scope_stats"]["start"],row.config["scope_stats"]["end"]) for row in linked)
            if any(left[1] > right[0] for left,right in zip(periods,periods[1:])):
                raise HTTPException(409,"조회 기간이 중복되는 전체 조회 건은 중복 집계를 방지하기 위해 묶을 수 없습니다.")
        from ...models import Dispatch
        if db.scalar(select(Dispatch.id).where(Dispatch.subject_id.in_([row.id for row in roots]))):
            raise HTTPException(409, "기존 승인 이력이 있는 건은 독립적으로 관리하세요.")
        if any(row.review.get("profile") != first.review.get("profile") for row in roots[1:]):
            raise HTTPException(409, "대상자 수정 정보가 다릅니다.")
        for row in linked[1:]:
            row.review_parent = first.id
        record(first, "탐지 연결 " + ", ".join(str(row.offense_id) for row in linked))
    elif data.action == "complete":
        result, opinion = data.result.strip(), data.reason.strip()
        if not result or not opinion:
            raise HTTPException(422, "메일 없이 완료하려면 검토 결과와 의견이 필요합니다.")
        for row in linked:
            update_progress(Change(targets=[Target(id=row.id,version=row.progress_version)],
                                   progress="소명 완료",reason="검토 완료 · "+result,
                                   review_comment=opinion), db, managed=True)
        for root in roots:
            record(root, "발송 없이 소명 완료 · "+result+" · "+opinion, stage="소명 완료",
                   result=result,completed=root.completed_at.isoformat())
    elif data.action == "exclude":
        if not data.reason.strip():
            raise HTTPException(422, "제외 사유가 필요합니다.")
        update_progress(Change(targets=[Target(id=r.id, version=r.progress_version) for r in linked],
                               progress="소명 제외", reason=data.reason.strip()), db, managed=True)
        for root in roots:
            record(root, "제외 · " + data.reason.strip())
    else:
        for root in roots:
            if any(s.config.get("summary_error") or s.config.get("summary_result")==[]
                   for s in members(db, root)):
                raise HTTPException(409, "요약 실패를 재처리한 후 요청하세요.")
            versions = bindings(db, root, sources[root.id])
            days = root.config.get("deadline_days")
            due = (datetime.now(KST).date()+timedelta(days=days)).isoformat() if days else ""
            record(root, "소명 요청 결정 · " + version_label(versions), stage="메일 작성", templates=versions, draft={"deadline":due})
    return {"id": roots[0].id, "count": len(roots)}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=254)
    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_position(cls, data):
        if isinstance(data, dict):
            return {k:v for k,v in data.items() if k != "position"}
        return data

    user_name: str = Field(min_length=1)
    department: str
    email: str
    version: int


@router.put("/{key}/profile")
def edit_profile(key: int, data: Profile, db: DB):
    root = require(db, Subject, key)
    group, _, _ = checked(db, root, Directory(db))
    if data.version != root.review.get("version", 0) or stage(group) not in ("검토 대기", "메일 작성"):
        raise HTTPException(409, "수정 가능한 최신 검토 건을 선택하세요.")
    draft = dict(root.review.get("draft", {}))
    if data.email != root.review.get("profile", {}).get("email", root.email or ""):
        draft.pop("recipient", None)
    record(root, "대상자 정보 수정", profile=data.model_dump(exclude={"version"}), draft=draft)
    return {"id": key}


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int
    recipient: str = Field("", max_length=254)
    cc: str = Field("", max_length=1000)
    subject: str = Field(min_length=1, max_length=2000)
    body: str = Field(min_length=1, max_length=50000)
    deadline: str = Field("", max_length=80)


def compose(db, key, version=None):
    root = require(db, Subject, key)
    group, inputs, profile = checked(db, root, Directory(db))
    if stage(group) != "메일 작성" or (version is not None and version != root.review.get("version")):
        raise HTTPException(409, "최신 메일 작성 건을 다시 확인하세요.")
    return root, inputs, profile


@router.get("/{key}/materials")
def materials(key: int, db: DB, response: Response, request: Request):
    response.headers["Cache-Control"] = "no-store"
    from .mail import preview
    return preview(request, *compose(db, key))[0]


def excel_settings_data(root, inputs):
    from .templates import position_field, position_columns
    fields = sorted({key for _, _, _, rows, _, _ in inputs for row in rows for key in row.payload
                     if key != "_qrm_verified_scope" and not position_field(key) and FIELD.fullmatch(key)})
    columns = root.review.get("excel_override")
    if columns is None:
        columns = root.review.get("templates", {}).get("excel", {}).get("columns") or default_template("excel", fields).columns
    if not root.review.get("templates",{}).get("excel",{}).get("id") and not root.review.get("excel_override"):
        columns = [{"label":"발생일시","variable":"log.devicetime","format":"kst","width":24}
                   if "devicetime" in fields else {"label":"탐지정책","variable":"policy","width":28}]
    return {"id": root.id, "version": root.review["version"], "policy_id": root.policy_id,
            "fields": fields, "columns": position_columns(columns) or default_template("excel", fields).columns, "override": "excel_override" in root.review,
            "detected_count": sum(len(rows) for _, _, _, rows, _, _ in inputs)}


class ExcelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    columns: list[TemplateColumn] | None = Field(None, min_length=1, max_length=50)


@router.get("/{key}/excel-settings")
def get_excel_settings(key: int, db: DB):
    root, inputs, _ = compose(db, key)
    return excel_settings_data(root, inputs)


@router.put("/{key}/excel-settings")
def save_excel_settings(key: int, data: ExcelSettings, db: DB):
    root, inputs, profile = compose(db, key, data.version)
    columns = None if data.columns is None else [c.model_dump() for c in data.columns]
    if columns is not None:
        allowed = {"log." + k for k in excel_settings_data(root, inputs)["fields"]}
        from .templates import BUILTIN_VARIABLES
        if len({c["label"] for c in columns}) != len(columns) or any(
            c["variable"] not in allowed and c["variable"] not in BUILTIN_VARIABLES for c in columns):
            raise HTTPException(422, "실제 반환 필드 또는 기본 변수와 중복되지 않는 열 제목을 선택하세요.")
    record(root, "건별 Excel 열 변경" if columns is not None else "정책 템플릿 Excel 열 복원", excel_override=columns)
    if columns is None:
        root.review = {k:v for k,v in root.review.items() if k != "excel_override"}
    # Validate all rows before persisting the change; approval is based on new output.
    build(root, inputs, profile)
    return excel_settings_data(root, inputs)


@router.put("/{key}/draft")
def save_draft(key: int, data: Draft, db: DB):
    root, inputs, profile = compose(db, key, data.version)
    addresses = ([x.strip() for x in data.recipient.split(",")] if data.recipient else []) + (
        [item.strip() for item in data.cc.split(",")] if data.cc else [])
    if any(c in data.recipient+data.cc for c in "\r\n"):
        raise HTTPException(422,"이메일 줄바꿈 금지")
    if any(not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", address) for address in addresses):
        raise HTTPException(422, "수신자와 참조 이메일 형식을 확인하세요.")
    if len({addr.casefold() for addr in addresses})!=len(addresses):
        raise HTTPException(422,"수신자와 참조 주소가 중복됩니다.")
    if data.deadline:
        try:
            date.fromisoformat(data.deadline)
        except ValueError:
            raise HTTPException(422, "기한은 YYYY-MM-DD 형식으로 입력하세요.") from None
    check_variables(data.subject)
    check_variables(data.body)
    try:
        body = SafeHTML().finish(data.body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    record(root, "메일 임시 저장", draft={**data.model_dump(exclude={"version"}), "body": body})
    build(root, inputs, profile)
    return {"id": key}


@router.post("/{key}/apply")
def apply_latest(key: int, version: int, db: DB):
    root, inputs, _ = compose(db, key, version)
    versions = bindings(db, root, inputs)
    record(root, "최신 템플릿 적용 · " + version_label(versions), templates=versions, draft={k:v for k,v in root.review.get("draft",{}).items() if k in ("recipient","cc","deadline")})
    return {"id": key}


@router.get("/{key}/excel")
def excel(key: int, version: int, db: DB, request: Request):
    from ...smtp import settings
    _, template, rows = build(*compose(db, key, version), mask=settings(request).mask)
    return workbook_response(template, rows, f"review-{key}.xlsx")


@router.get("/{key}/evidence/{number}")
def evidence(key:int,number:int,db:DB):
    root=require(db,Subject,key)
    members(db,root)
    item=next((i for i in root.review.get("evidence",[]) if i["round"]==number),None)
    if not item:
        raise HTTPException(404)
    body=require(db,Control,f"reply:{key}:{number}").data["text"].encode("utf8")
    if hashlib.sha256(body).hexdigest()!=item["sha256"]:
        raise HTTPException(409,"회신 증빙 무결성 오류")
    return Response(body,media_type="application/octet-stream",headers={
        "Cache-Control":"no-store", "Content-Disposition":f'attachment; filename="reply-{key}-{number}.txt"',
        "X-Content-Type-Options":"nosniff"})


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    action: Literal["회신 완료", "소명 완료", "추가 소명", "재처리", "제외"]
    replied: date | None = None
    evidence_text: str | None = Field(None,max_length=65536)
    response: str = Field("", max_length=10000)
    result: str = Field("", max_length=200)
    comment: str = Field("", max_length=4000)
    reason: str = Field("", max_length=1000)


@router.post("/{key}/transition")
def transition(key: int, data: Transition, db: DB):
    root = require(db, Subject, key)
    group = members(db, root)
    action = data.action
    allowed = {"회신 완료": ("소명 진행",), "소명 완료": ("회신 완료",),
               "추가 소명": ("회신 완료", "소명 진행"), "재처리": ("소명 완료", "제외"),
               "제외": ("메일 작성", "소명 진행", "회신 완료")}
    if stage(group) not in allowed[action] or root.review.get("version",0) != data.version:
        raise HTTPException(409, "현재 단계에서 처리할 수 없습니다.")
    changes = {"stage":action}
    if data.evidence_text is not None:
        if action!="회신 완료" or os.getenv("QRM_REPLY_EVIDENCE")!="1":
            raise HTTPException(403,"회신 증빙 첨부를 허용하지 않습니다.")
        body=data.evidence_text.encode("utf8")
        if not body.strip() or len(body)>65536 or b"\0" in body:
            raise HTTPException(422,"회신 증빙은 UTF-8 텍스트 64 KiB 이하만 지원합니다.")
        number=root.review.get("round",1)
        db.add(Control(key=f"reply:{key}:{number}",data={"text":data.evidence_text}))
        changes["evidence"]=[*root.review.get("evidence",[]),{"round":number,"sha256":hashlib.sha256(body).hexdigest()}]
    description = action
    progress = action
    response, comment = root.response_text, root.review_comment
    if action == "회신 완료":
        sent = datetime.fromisoformat(root.review["sent"]).astimezone(KST).date()
        if not data.response.strip() or not data.replied or not sent <= data.replied <= datetime.now(KST).date():
            raise HTTPException(422, "발송일부터 오늘 사이의 회신일과 소명 내용이 필요합니다.")
        changes["replied"] = data.replied.isoformat()
        response = data.response
        description += f" · {data.replied} · {response}"
    elif action == "소명 완료":
        if not data.result.strip() or not data.comment.strip():
            raise HTTPException(422, "검토 결과 및 의견이 필요합니다.")
        changes.update(result=data.result, completed=datetime.now(timezone.utc).isoformat())
        comment = data.comment
        description += f" · {data.result} · {comment}"
    else:
        if not data.reason.strip():
            raise HTTPException(422, "처리 사유가 필요합니다.")
        description += " · " + data.reason
        if action == "제외":
            progress = "소명 제외"
        else:
            progress = "재소명 요청" if action == "추가 소명" else "소명 대기"
            changes["round"] = root.review.get("round",1) + 1
            changes.update(stage="메일 작성" if action == "추가 소명" else "검토 대기",
                           sent=None, replied=None, completed=None, result="")
            response = comment = ""
    for row in group:
        update_progress(Change(targets=[Target(id=row.id, version=row.progress_version)],
                               progress=progress, reason=data.reason or action, response_text=response,
                               review_comment=comment), db, managed=True)
        if progress in ("재소명 요청", "소명 대기"):
            row.requested_at = None
    if action in ("추가 소명","재처리"):
        changes["additional"] = action == "추가 소명"
    record(root, description, **changes)
    return {"stage":changes["stage"]}


class Assignment(BaseModel):
    owner: str = Field(max_length=100)
    memo: str = Field(max_length=2000)
    targets: list[Target] = Field(min_length=1,max_length=100)


@router.post("/assign")
def assign(data: Assignment, db: DB):
    for target in data.targets:
        root = require(db, Subject, target.id)
        if stage(members(db,root)) not in ("검토 대기","메일 작성","소명 진행","회신 완료") or root.review.get("version",0)!=target.version:
            raise HTTPException(409,"최신 처리 가능 건을 선택하세요.")
        record(root, f"담당자 {data.owner} · 메모 {data.memo}",owner=data.owner,memo=data.memo)
    return {"count":len(data.targets)}


@router.post("/export")
def export_reviews(targets: list[Target], db: DB):
    if not 1 <= len(targets) <= 1000 or len({t.id for t in targets}) != len(targets):
        raise HTTPException(422, "중복 없이 1~1000건을 선택하세요.")
    from types import SimpleNamespace
    from .templates import safe_cell, kst
    headers = ["번호","시스템","정책","대상자","상태","탐지일 KST","최초 발송","기한","회신일","완료일","담당자","변경 이력"]
    rows = []
    for target in targets:
        root = require(db, Subject, target.id)
        row = describe(db, root, members(db,root))
        if row["version"] != target.version:
            raise HTTPException(409, "목록을 갱신하세요.")
        rows.append([safe_cell(v) for v in [root.id,row["service"],row["policy"],row["user_id"],row["stage"],
                     ", ".join(kst(d.isoformat()) for d in row["detected"]),kst(row["first_sent"]) if row["first_sent"] else "",
                     row["deadline"],row["replied"],kst(row["completed"]) if row["completed"] else "",row["owner"],
                     " / ".join(kst(h["time"])+" "+h["action"] for h in root.review.get("history",[]))]])
    return workbook_response(SimpleNamespace(columns=[{"label":k} for k in headers],options={}),rows,"history.xlsx")

class BulkTransition(BaseModel):
    targets: list[Target] = Field(min_length=1,max_length=100)
    action: Literal["제외","재처리"]
    reason: str = Field(min_length=1,max_length=1000)


@router.post("/batch-transition")
def batch_transition(data: BulkTransition, db: DB):
    if len({t.id for t in data.targets})!=len(data.targets) or not data.reason.strip():
        raise HTTPException(422,"중복 없는 대상과 처리 사유가 필요합니다.")
    # Validate every target before performing any transition in the same transaction.
    allowed = {"제외":("메일 작성","소명 진행","회신 완료"),"재처리":("소명 완료","제외")}
    for target in data.targets:
        root=require(db,Subject,target.id)
        if stage(members(db,root)) not in allowed[data.action] or root.review.get("version",0)!=target.version:
            raise HTTPException(409,"상태 또는 버전이 변경되었습니다. 목록을 새로고침하세요.")
    for target in data.targets:
        transition(target.id,Transition(version=target.version,action=data.action,reason=data.reason),db)
    return {"count":len(data.targets)}


@router.post("/batch-excel")
def batch_excel(targets: list[Target], request: Request, db: DB):
    import io, zipfile
    from .templates import workbook_bytes
    from ...smtp import settings
    if not 1<=len(targets)<=10 or len({t.id for t in targets})!=len(targets):
        raise HTTPException(422,"메일 작성 건을 중복 없이 1~10건 선택하세요.")
    data=io.BytesIO()
    with zipfile.ZipFile(data,"w",zipfile.ZIP_DEFLATED) as archive:
        for target in targets:
            root,inputs,profile=compose(db,target.id,target.version)
            if sum(len(item[3]) for item in inputs)>50000:
                raise HTTPException(422,"개별 상세 행 50,000개 초과")
            _, template, rows=build(root,inputs,profile,mask=settings(request).mask)
            _, content=workbook_bytes(template,rows,f"review-{target.id}.xlsx")
            if len(content)>25*1024**2 or data.tell()+len(content)>50*1024**2:
                raise HTTPException(422,"Excel 묶음 용량 상한 초과")
            archive.writestr(f"review-{target.id}.xlsx",content)
    return Response(data.getvalue(),media_type="application/zip",headers={"Cache-Control":"no-store",
          "Content-Disposition":'attachment; filename="review-details.zip"',"X-Content-Type-Options":"nosniff"})
