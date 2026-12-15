from ...aql import row_scope, VERIFIED_SCOPE, scope_matches_plan
import html
import json
import re
from io import BytesIO
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from typing import Literal
from urllib.parse import quote
from html.parser import HTMLParser
from typing import Annotated

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import select

from ...collection import identify
from ...database import DB, require
from ...models import (
    DocumentTemplate, LogRow, Offense, Policy, Service, Subject, TemplateRevision,
)
from ...roster import Directory

router = APIRouter(prefix="/templates", tags=["소명자료 템플릿"])
KINDS = {"mail", "summary", "excel"}
BUILTIN_VARIABLES = {
    "case_id", "offense_id", "detected_at", "user_id", "user_name", "email", "policy",
    "service", "explanation", "progress", "response_text", "review_comment",
    "count", "summary", "department", "deadline",
}
VARIABLE = re.compile(r"\{\{\s*([A-Za-z][\w .-]{0,103}?)\s*\}\}")
FIELD = re.compile(r"^[\w][\w .-]{0,99}$")
ALLOWED_TAGS = {
    "p", "br", "strong", "em", "b", "i", "ul", "ol", "li", "h1", "h2", "h3",
    "table", "thead", "tbody", "tr", "th", "td",
}
VOID_TAGS = {"br"}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


class TemplateColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: int = Field(20, ge=5, le=100)
    format: Literal["auto", "text", "number", "kst"] = "auto"
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    variable: str = Field(min_length=1, max_length=120)

    @field_validator("label")
    @classmethod
    def valid_label(cls, value):
        if position_field(value):
            raise ValueError("직급 열은 지원하지 않습니다.")
        return value

    @field_validator("variable")
    @classmethod
    def valid_variable(cls, value):
        if not valid_variable(value):
            raise ValueError("등록된 템플릿 변수 또는 log.필드 형식을 사용하세요.")
        return value


class OutputSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    heading: str = Field("정보보안 이상행위 소명 요청", max_length=200)
    intro: str = Field("안녕하세요. 아래 탐지 내역을 확인하고 회신 부탁드립니다.", max_length=2000)
    signature: str = Field("정보보호팀", max_length=500)
    filename: str = Field("상세_탐지내역.xlsx", min_length=1, max_length=120)
    sheet: str = Field("상세 내역", min_length=1, max_length=31)
    header: bool = True
    filter: bool = True

    @field_validator("filename", "sheet")
    @classmethod
    def validate_name(cls, value):
        if re.search(r'[\\/:*?"<>|\[\]\x00-\x1f]', value) or value.startswith("'") or value.endswith("'"):
            raise ValueError("파일명 또는 시트명 형식 오류")
        return value


class TemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    service_id: int | None = Field(None, gt=0)
    policy_id: int | None = Field(None, gt=0)
    subject_template: str = Field("", max_length=2000)
    body_template: str = Field("", max_length=50000)
    options: OutputSettings | None = None
    columns: list[TemplateColumn] = Field(default_factory=list, max_length=50)
    active: bool = True


class SafeHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.output = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS or attrs:
            raise ValueError("HTML은 허용된 서식 태그만 사용할 수 있습니다.")
        self.output.append(f"<{tag}>")
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag != "br" or attrs:
            raise ValueError("HTML은 허용된 서식 태그만 사용할 수 있습니다.")
        self.output.append("<br>")

    def handle_endtag(self, tag):
        if tag not in ALLOWED_TAGS or tag in VOID_TAGS or not self.stack or self.stack.pop() != tag:
            raise ValueError("HTML 태그의 짝과 순서를 확인하세요.")
        self.output.append(f"</{tag}>")

    def handle_data(self, data):
        self.output.append(html.escape(data, quote=False))

    def finish(self, value):
        self.feed(value)
        self.close()
        if self.stack:
            raise ValueError("닫히지 않은 HTML 태그가 있습니다.")
        return "".join(self.output)


def position_field(value):
    return str(value).removeprefix("log.").strip().casefold() in {"position", "직급"}


def position_columns(columns):
    filtered = [c for c in columns if not position_field(c["variable"]) and not position_field(c["label"])]
    # Legacy title-only layouts must not silently widen to every raw log field.
    return filtered if filtered or not columns else [{"label":"사용자 ID","variable":"user_id","width":20,"format":"text"}]



def valid_variable(value):
    return not position_field(value) and (value in BUILTIN_VARIABLES or (
        value.startswith("log.") and bool(FIELD.fullmatch(value[4:]))
    ))


def check_variables(value):
    for match in VARIABLE.finditer(value):
        if not valid_variable(match.group(1)) and not position_field(match.group(1)):
            raise HTTPException(422, f"지원하지 않는 템플릿 변수입니다: {match.group(1)}")
    remainder = VARIABLE.sub("", value)
    if "{{" in remainder or "}}" in remainder:
        raise HTTPException(422, "템플릿 변수의 괄호 형식을 확인하세요.")


def checked_kind(kind):
    if kind not in KINDS:
        raise HTTPException(404, "템플릿 종류를 찾을 수 없습니다.")
    return kind


def normalize_template(db, kind, data, *, exclude_id=None):
    checked_kind(kind)
    body_template = data.body_template
    if kind == "mail":
        if not data.subject_template.strip() or not data.body_template.strip() or data.columns:
            raise HTTPException(422, "메일 제목과 본문을 입력하고 Excel 열은 비워 두세요.")
        check_variables(data.subject_template)
        check_variables(body_template)
        try:
            body_template = SafeHTML().finish(body_template)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    elif kind == "summary":
        if not data.body_template.strip() or data.subject_template or data.columns:
            raise HTTPException(422, "요약 본문을 입력하고 메일 제목과 Excel 열은 비워 두세요.")
        check_variables(data.body_template)
        if "summary" in {match.group(1) for match in VARIABLE.finditer(data.body_template)}:
            raise HTTPException(422, "요약 템플릿은 {{summary}} 변수를 참조할 수 없습니다.")
    elif kind == "excel":
        if not data.columns or data.subject_template or data.body_template:
            raise HTTPException(422, "Excel 열을 하나 이상 입력하고 메일·요약 본문은 비워 두세요.")
        labels = [column.label for column in data.columns]
        if len(set(labels)) != len(labels):
            raise HTTPException(422, "Excel 열 제목은 서로 달라야 합니다.")

    policy = db.get(Policy, data.policy_id) if data.policy_id else None
    if data.policy_id and not policy:
        raise HTTPException(422, "연결할 정책이 없습니다.")
    service_id = policy.service_id if policy else data.service_id
    if policy and data.service_id is not None and data.service_id != policy.service_id:
        raise HTTPException(422, "정책과 연결된 업무 시스템이 일치하지 않습니다.")
    if service_id is not None and not db.get(Service, service_id):
        raise HTTPException(422, "연결할 업무 시스템이 없습니다.")
    if data.active:
        query = select(DocumentTemplate.id).where(
            DocumentTemplate.kind == kind,
            DocumentTemplate.active.is_(True),
            DocumentTemplate.service_id == service_id if service_id is not None else DocumentTemplate.service_id.is_(None),
            DocumentTemplate.policy_id == data.policy_id if data.policy_id is not None else DocumentTemplate.policy_id.is_(None),
        )
        if exclude_id is not None:
            query = query.where(DocumentTemplate.id != exclude_id)
        if db.scalar(query.limit(1)):
            raise HTTPException(409, "같은 적용 범위에 활성 템플릿이 이미 있습니다.")
    return {
        "name": data.name,
        "service_id": service_id,
        "policy_id": data.policy_id,
        "subject_template": data.subject_template,
        "body_template": body_template,
        "options": data.options.model_dump(include={"heading", "intro", "signature"} if kind == "mail"
                                           else {"filename", "sheet", "header", "filter"}) if data.options else {},
        "columns": [column.model_dump() for column in data.columns],
        "active": data.active,
    }


def snapshot(template):
    return {
        key: getattr(template, key)
        for key in ("kind", "name", "service_id", "policy_id", "subject_template",
                    "body_template", "columns", "options", "active", "version")
    }


def add_revision(db, template):
    db.add(TemplateRevision(
        template_id=template.id, version=template.version, snapshot=snapshot(template),
    ))


def public_template(template):
    return {
        **snapshot(template),
        "columns": position_columns(template.columns),
        "id": template.id,
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def default_template(kind, fields=()):
    """공통 양식이 없는 경우에만 적용하는 내장 버전. 사용자 양식과 충돌하지 않는다."""
    checked_kind(kind)
    names = {"mail":"기본 소명 요청 메일", "excel":"기본 상세 탐지 내역", "summary":"기본 탐지 요약"}
    template = SimpleNamespace(id=0, kind=kind, name=names[kind], version=1, active=True,
                               service_id=None, policy_id=None, options=OutputSettings().model_dump(),
                               subject_template="", body_template="", columns=[])
    if kind=="mail":
        template.subject_template = "[정보보호] 이상행위 소명 요청"
        template.body_template = "<p>업무 목적과 발생 사유를 작성하여 회신해 주세요. 상세 내역은 첨부파일을 참고해 주세요.</p>"
    elif kind=="summary":
        template.body_template = "{{count}}건"
    else:
        template.columns = ([{"label":"발생일시","variable":"log.devicetime","format":"kst","width":24}]
                            if "devicetime" in fields else
                            [{"label":"탐지정책","variable":"policy","width":28}] if fields else [])
    return template


def sample_workbook():
    row = SimpleNamespace(offense_id=1, payload={"user_id":"demo-01","event_time":"2026-12-01 09:00","action":"가상 조회"})
    sheet = default_template("excel", row.payload)
    sheet.columns = [{"label":key,"variable":"log."+key,"width":22} for key in row.payload]
    return sheet, excel_rows(sheet,[row],{},row.payload)


@router.get("/defaults/excel/sample")
def example_excel():
    template, rows = sample_workbook()
    return workbook_response(template,rows,"sample.xlsx")


@router.get("/defaults/{kind}")
def show_default(kind:str):
    from ...materials import report
    row = default_template(kind)
    example = {}
    if kind=="excel":
        sheet, rows = sample_workbook()
        example = {"headers":[c["label"] for c in sheet.columns], "rows":rows}
        # 복사할 때는 모든 정책에 있는 공통 열로 시작하고 Raw 열은 관리자가 선택한다.
        row.columns = [{"label":label,"variable":key} for label,key in (
            ("Offense ID","offense_id"), ("탐지일 (KST)","detected_at"), ("사용자 ID","user_id"), ("이름","user_name"))]
    values = {key:"" for key in BUILTIN_VARIABLES}
    values.update(user_name="가상 대상자",user_id="demo-01",service="가상 시스템",policy="가상 정책",count=2)
    return {**snapshot(row), "id":row.id, **example,
            "preview":report(values,row.body_template,[{"탐지일":"2026-12-01","탐지정책":values["policy"],"탐지건수":2}],row.options) if kind=="mail" else ""}


@router.post("/sample/{kind}/preview")
def sample(kind: str, data: TemplateInput, db: DB):
    from ...materials import report

    template = normalize_template(db, kind, data.model_copy(update={"active": False}))
    values = {name: "예시" for name in BUILTIN_VARIABLES}
    values.update(user_name="가상 대상자", service="가상 시스템", policy="가상 정책", count=1)
    for match in VARIABLE.finditer(data.body_template + " " + data.subject_template):
        values.setdefault(match.group(1), "예시")
    body = render(template["body_template"], values, escape_values=True)
    return {"html": report(values, body, [{"탐지일":"2026-12-01","탐지정책":values["policy"],"탐지건수":1}], template["options"]) if kind == "mail" else body,
            "subject": render(data.subject_template, values),
            "headers": [c.label for c in data.columns]}


@router.get("/raw-fields/available")
def available_fields(db: DB, policy_id: int | None = None, service_id: int | None = None):
    query = select(LogRow.payload, Subject.config).join(Subject, Subject.id == LogRow.subject_id).join(
        Offense, Offense.id == Subject.offense_id).where(Offense.status == "수집 완료")
    if policy_id:
        query = query.where(Subject.policy_id == policy_id)
    if service_id:
        query = query.where(Subject.config["service_id"].as_integer() == service_id)
    return sorted({field for payload, _ in db.execute(query.limit(1000)) for field in payload if field != VERIFIED_SCOPE and not position_field(field) and FIELD.fullmatch(field)})


@router.get("/{kind}")
def list_templates(kind: str, db: DB):
    checked_kind(kind)
    rows = db.scalars(select(DocumentTemplate).where(
        DocumentTemplate.kind == kind
    ).order_by(DocumentTemplate.active.desc(), DocumentTemplate.name, DocumentTemplate.id)).all()
    return [public_template(row) for row in rows]


@router.post("/{kind}", status_code=201)
def create_template(kind: str, data: TemplateInput, db: DB):
    values = normalize_template(db, kind, data)
    template = DocumentTemplate(kind=kind, version=1, **values)
    db.add(template)
    db.flush()
    add_revision(db, template)
    return {"id": template.id, "version": template.version}


@router.put("/{kind}/{key}")
def update_template(kind: str, key: int, data: TemplateInput, db: DB):
    checked_kind(kind)
    template = require(db, DocumentTemplate, key)
    if template.kind != kind:
        raise HTTPException(404, "템플릿을 찾을 수 없습니다.")
    values = normalize_template(db, kind, data, exclude_id=key)
    if any(getattr(template, name) != value for name, value in values.items()):
        for name, value in values.items():
            setattr(template, name, value)
        template.version += 1
        db.flush()
        add_revision(db, template)
    return {"id": template.id, "version": template.version}


@router.post("/{kind}/{key}/duplicate", status_code=201)
def duplicate_template(kind: str, key: int, db: DB):
    checked_kind(kind)
    source = require(db, DocumentTemplate, key)
    if source.kind != kind:
        raise HTTPException(404, "템플릿을 찾을 수 없습니다.")
    clone = DocumentTemplate(
        kind=source.kind,
        name=f"{source.name} 복사본",
        service_id=None,
        policy_id=None,
        subject_template=source.subject_template,
        body_template=source.body_template,
        options=source.options,
        columns=json.loads(json.dumps(position_columns(source.columns))),
        active=False,
        version=1,
    )
    db.add(clone)
    db.flush()
    add_revision(db, clone)
    return {"id": clone.id, "version": clone.version}


@router.post("/{kind}/{key}/deactivate")
def deactivate_template(kind: str, key: int, db: DB):
    checked_kind(kind)
    template = require(db, DocumentTemplate, key)
    if template.kind != kind:
        raise HTTPException(404, "템플릿을 찾을 수 없습니다.")
    if template.active:
        template.active = False
        template.version += 1
        db.flush()
        add_revision(db, template)
    return {"id": template.id, "active": template.active, "version": template.version}


@router.get("/{kind}/{key}/versions")
def template_versions(kind: str, key: int, db: DB):
    checked_kind(kind)
    template = require(db, DocumentTemplate, key)
    if template.kind != kind:
        raise HTTPException(404, "템플릿을 찾을 수 없습니다.")
    rows = db.scalars(select(TemplateRevision).where(
        TemplateRevision.template_id == key
    ).order_by(TemplateRevision.version.desc())).all()
    return [{"version": row.version, "snapshot": row.snapshot, "created_at": row.created_at} for row in rows]


def render(template, values, *, escape_values=False):
    check_variables(template)
    variables = {match.group(1) for match in VARIABLE.finditer(template)}
    missing = sorted(k for k in variables - values.keys() if not position_field(k))
    if missing:
        raise HTTPException(422, "대상자 자료에 템플릿 변수가 없습니다: " + ", ".join(missing))

    def replace(match):
        value = "" if position_field(match.group(1)) else values[match.group(1)]
        if value is None:
            text = ""
        elif isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        else:
            text = str(value)
        return html.escape(text, quote=True) if escape_values else text

    return VARIABLE.sub(replace, template)


def raw_department(inputs):
    """Resolve department from the policy's explicitly mapped, validated rows."""
    from ...aql import field_value
    fields = set()
    candidates = set()
    for subject, rows in inputs:
        field = subject.config.get("field_mapping", {}).get("department")
        if not field or field == VERIFIED_SCOPE:
            continue
        fields.add(field)
        for row in rows:
            value = field_value(row.payload, field)
            if isinstance(value, str) and value.strip() and len(value.strip()) <= 254:
                candidates.add(value.strip())
    return {"fields": sorted(fields), "candidates": sorted(candidates),
            "conflict": len(candidates) > 1}


def subject_data(db, subject_id, *, review=False, directory=None):
    subject = require(db, Subject, subject_id)
    offense = require(db, Offense, subject.offense_id)
    if offense.status != "수집 완료":
        raise HTTPException(409, "수집 완료된 소명 건만 미리보기할 수 있습니다.")
    recipient, status = (directory or Directory(db)).resolve(subject.user_id, subject.user_name)
    if not review and (subject.status != "정상" or status != "정상" or not recipient or recipient != subject.email):
        raise HTTPException(409, "현재 수신자 매핑이 유효하지 않습니다. 명단과 소명 건을 다시 확인하세요.")
    rows = db.scalars(select(LogRow).where(LogRow.subject_id == subject.id).order_by(LogRow.sequence)).all()
    if not rows:
        raise HTTPException(409, "대상자 전용 로그가 없어 소명자료를 만들 수 없습니다.")
    expected = (subject.user_id, subject.user_name)
    allowed_fields = {key for row in rows for key in row.payload if key != VERIFIED_SCOPE and not position_field(key) and FIELD.fullmatch(key)}
    for row in rows:
        try:
            identity = identify(row.payload, subject.config)
        except (KeyError, TypeError):
            identity = None
        if (row.offense_id != offense.id or row_scope(row.payload).get("offense_id", offense.id) != offense.id
                or (row.user_id, row.user_name) != expected or identity != expected):
            raise HTTPException(409, "대상자와 원본 로그의 연결이 일치하지 않습니다.")
        if (row_scope(row.payload).get("policy_id",subject.policy_id) != subject.policy_id
                or row_scope(row.payload).get("service_id",subject.config.get("service_id")) != subject.config.get("service_id")):
            raise HTTPException(409, "원본 시스템 또는 정책이 소명 건과 다릅니다.")
        pairs = subject.config.get("pairs", [])
        if pairs and not scope_matches_plan(row.payload,subject.config):
            raise HTTPException(409, "원본 로그의 정책 매핑이 대상자 소명 건과 다릅니다.")
    policy = db.get(Policy, subject.policy_id)
    service_name = subject.config.get("service", "")
    values = {
        "case_id": f"QRM-{offense.id}-{subject.id}",
        "offense_id": offense.id,
        "detected_at": offense.detected_at.isoformat(),
        "user_id": subject.user_id,
        "user_name": subject.user_name,
        "email": recipient,
        "policy": subject.config.get("name", policy.name if policy else ""),
        "service": service_name,
        "explanation": subject.config.get("explanation", ""),
        "progress": subject.progress,
        "response_text": subject.response_text,
        "review_comment": subject.review_comment,
        "count": len(rows),
    }
    values.update((directory or Directory(db)).profile(subject.user_id, subject.user_name))
    dept = raw_department([(subject, rows)])
    if len(dept["candidates"]) == 1:
        values["department"] = dept["candidates"][0]
    elif dept["conflict"]:
        values["department"] = ""
    values["deadline"] = ""
    dynamic = set()
    for field in allowed_fields:
        if any(field in row.payload for row in rows):
            dynamic.add(field)
            values[f"log.{field}"] = " · ".join(
                dict.fromkeys(str(row.payload[field]) for row in rows
                              if field in row.payload and row.payload[field] is not None)
            )
    return subject, offense, recipient, rows, values, dynamic


def resolve_template(db, kind, service_id, policy_id, *, fields=()):
    candidates = db.scalars(select(DocumentTemplate).where(
        DocumentTemplate.kind == kind, DocumentTemplate.active.is_(True)
    )).all()
    def priority(row):
        if row.policy_id == policy_id and row.service_id == service_id:
            return 2
        if row.policy_id is None and row.service_id == service_id:
            return 1
        if row.policy_id is None and row.service_id is None:
            return 0
        return -1

    matches = [row for row in candidates if priority(row) >= 0]
    matches.sort(key=priority, reverse=True)
    if not matches:
        return default_template(kind, fields)
    if sum(priority(row) == priority(matches[0]) for row in matches) > 1:
        raise HTTPException(409, f"{kind} 템플릿 매핑이 충돌합니다.")
    selected = matches[0]
    if kind == "excel":
        data = snapshot(selected)
        columns = position_columns(data["columns"])
        return SimpleNamespace(id=selected.id, **{**data, "columns":columns})
    return selected


def safe_cell(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        value = str(value)
    if type(value) is int and abs(value) >= 10**15:
        return str(value)
    if isinstance(value, str):
        if value.lstrip().startswith(("=", "+", "-", "@")):
            value = "'" + value
        if len(value.encode("utf-16-le")) > 65534 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
            raise HTTPException(422, "Excel 셀 길이 또는 제어 문자를 확인하세요. 잘린 자료는 발송할 수 없습니다.")
    return value


def kst(value):
    try:
        if isinstance(value, str) and re.fullmatch(r"[0-9]{13}", value):
            value = int(value)
        stamp = (datetime.fromtimestamp(value / 1000, timezone.utc) if type(value) in (int, float)
                 else datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        if not stamp.tzinfo:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        raise HTTPException(422, "KST 변환 대상 시각을 확인하세요.") from None


def excel_rows(template, rows, values, dynamic, limit=None, *, by_offense=None):
    selected_rows = rows if limit is None else rows[:limit]
    output = []
    for row in selected_rows:
        row_values = {
            **values,
            **(by_offense or {}).get(row.offense_id, {}),
            **{f"log.{field}": row.payload.get(field) for field in dynamic},
        }
        rendered = []
        for column in template.columns:
            variable = column["variable"]
            if variable not in row_values:
                raise HTTPException(422, f"대상자 자료에 템플릿 변수가 없습니다: {variable}")
            cell = row_values[variable]
            fmt = column.get("format", "auto")
            if cell is not None and cell != "***":
                if (variable in ("user_id", "log.user_id") or
                        re.fullmatch(r"[+-]?(?:0\d+|\d{16,})", str(cell))):
                    cell = str(cell)
                elif fmt == "kst" or (fmt == "auto" and variable == "detected_at"):
                    cell = kst(cell)
                elif fmt == "text":
                    cell = str(cell)
                elif fmt == "number":
                    try:
                        import math
                        cell = float(cell)
                        if not math.isfinite(cell):
                            raise ValueError
                    except (TypeError, ValueError, OverflowError):
                        raise HTTPException(422, "숫자 열의 값을 확인하세요.") from None
            rendered.append(safe_cell(cell))
        output.append(rendered)
    return output


@router.get("/subjects/{subject_id}/preview")
def preview_subject(subject_id: int, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    subject, offense, recipient, rows, values, dynamic = subject_data(db, subject_id)
    policy = db.get(Policy, subject.policy_id)
    service_id = subject.config.get("service_id") or (policy.service_id if policy else None)
    policy_id = subject.policy_id
    mail = resolve_template(db, "mail", service_id, policy_id)
    summary = resolve_template(db, "summary", service_id, policy_id)
    excel = resolve_template(db, "excel", service_id, policy_id, fields=dynamic)
    summary_text = render(summary.body_template, values)
    material_values = {**values, "summary": summary_text}
    mail_values = material_values
    mail_subject = render(mail.subject_template, mail_values)
    if "\r" in mail_subject or "\n" in mail_subject:
        raise HTTPException(422, "메일 제목에 줄바꿈을 사용할 수 없습니다.")
    html_body = render(mail.body_template, mail_values, escape_values=True)
    if not mail.id:
        from ...materials import report, summary_rows
        html_body = report(mail_values, html_body, summary_rows(subject,offense,rows), mail.options)
    return {
        "subject_id": subject.id,
        "recipient": recipient,
        "email": {
            "template": mail.name, "version": mail.version, "subject": mail_subject,
            "body_html": html_body,
        },
        "summary": {"template": summary.name, "version": summary.version, "text": summary_text},
        "excel": {
            "filename": excel.options.get("filename"),
            "template": excel.name, "version": excel.version,
            "headers": [column["label"] for column in excel.columns],
            "rows": excel_rows(excel, rows, material_values, dynamic, limit=200),
            "row_count": len(rows),
            "truncated": len(rows) > 200,
        },
        "generated_at": datetime.now(timezone.utc),
    }


@router.get("/subjects/{subject_id}/excel")
def download_subject_excel(subject_id: int, db: DB):
    subject, _, _, rows, values, dynamic = subject_data(db, subject_id)
    policy = db.get(Policy, subject.policy_id)
    service_id = subject.config.get("service_id") or (policy.service_id if policy else None)
    template = resolve_template(db, "excel", service_id, subject.policy_id, fields=dynamic)
    if any(column["variable"] == "summary" for column in template.columns):
        summary = resolve_template(db, "summary", service_id, subject.policy_id)
        values = {**values, "summary": render(summary.body_template, values)}
    return workbook_response(template, excel_rows(template, rows, values, dynamic),
                             f"subject-{subject.id}-v{template.version}.xlsx")


def workbook_bytes(template, data, fallback):
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    settings = template.options
    filename = settings.get("filename", fallback)
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"
    workbook = Workbook(write_only=True)
    worksheet = workbook.create_sheet(settings.get("sheet", "소명자료"))
    for i, column in enumerate(template.columns, 1):
        worksheet.column_dimensions[get_column_letter(i)].width = column.get("width", 20)
    if settings.get("header", True):
        worksheet.append([safe_cell(column["label"]) for column in template.columns])
        if settings.get("filter"):
            worksheet.auto_filter.ref = f"A1:{get_column_letter(len(template.columns))}{len(data)+1}"
    for row in data:
        worksheet.append(row)
    workbook.properties.creator = "QRadar Response Manager"
    output = BytesIO()
    workbook.save(output)
    return filename, output.getvalue()


def workbook_response(template, data, fallback):
    filename, content = workbook_bytes(template, data, fallback)
    return StreamingResponse(
        BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f"attachment; filename={fallback}; filename*=UTF-8''{quote(filename)}",
        },
    )
