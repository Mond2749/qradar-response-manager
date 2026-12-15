"""서버에서 검증한 단일 검토 건의 메일과 첨부자료를 함께 구성한다."""
from html import escape
from types import SimpleNamespace

from fastapi import HTTPException

from .aql import QueryError, checked_id, field_value, numeric_id, VERIFIED_SCOPE
from .api.v1.templates import default_template, excel_rows, kst, render, resolve_template, snapshot, position_field, position_columns


def bindings(db, root, inputs=()):
    fields = {key for data in inputs for row in data[3] for key in row.payload if key != VERIFIED_SCOPE and not position_field(key)}
    versions = {}
    for kind in ("mail", "summary", "excel"):
        row = resolve_template(db, kind, root.config["service_id"], root.policy_id, fields=fields)
        versions[kind] = {"id": row.id, **snapshot(row)}
    return versions


def version_label(versions):
    return " · ".join(f'{v["name"]} v{v["version"]}' for v in versions.values()) or "기본 보고서"


def summary_rows(subject, offense, rows):
    config = subject.config
    if not config.get("summary_aql"):
        from collections import Counter
        time_field = config.get("field_mapping", {}).get("event_time") or "devicetime"
        def date(row):
            value = field_value(row.payload, "devicetime")
            if value is None and time_field.casefold() != "devicetime":
                value = field_value(row.payload, time_field)
            if value is None:
                return "미확인"
            try:
                return kst(value)[:10]
            except HTTPException:
                return "미확인"
        counts = Counter(date(row) for row in rows)
        policy = config.get("name") or "미지정"
        return [{"탐지일": day, "탐지정책": policy, "탐지건수": count}
                for day, count in sorted(counts.items())]
    result = config.get("summary_result")
    if result is None and offense.origin != "mock":
        return []
    if result is None:
        from .summary import local_summary
        try:
            result = local_summary(config, offense.event, [r.payload for r in rows], subject.user_id)
        except (QueryError, KeyError, ValueError) as exc:
            raise HTTPException(422, "기존 Summary 설정을 확인하세요.") from exc
    output = []
    for row in result:
        try:
            uid = checked_id(field_value(row, config["user_id_field"]))
        except QueryError:
            uid = None
        if (uid != subject.user_id or (offense.origin == "mock" and row.get("user_id",subject.user_id) != subject.user_id)
                or row.get("policy_id",subject.policy_id) != subject.policy_id
                or row.get("service_id",config.get("service_id")) != config.get("service_id")
                or (row.get("offense_id") is not None and numeric_id(row["offense_id"]) != offense.id)):
            raise HTTPException(409, "Summary 대상자 불일치")
        specs=config.get("aggregation",{}).get("summary_schema",[])
        if specs:
            output.append({s.get("label",s["key"]):kst(row[s["key"]]) if s.get("format")=="kst" and row.get(s["key"]) is not None
                           else row.get(s["key"]) for s in specs if not position_field(s.get("label",s["key"])) and not position_field(s["key"])})
            continue
        fields = config.get("summary_fields") or row.keys()
        if not set(fields) <= row.keys():
            raise HTTPException(422, "Summary 결과에 없는 필드입니다.")
        output.append({key: row[key] for key in fields if key != "Offense" and not position_field(key)})
    return output


def summaries_for(inputs):
    """Aggregate default daily counts by policy while preserving explicit custom Summary AQL."""
    from collections import Counter
    daily = Counter()
    custom = []
    for subject, offense, _, rows, values, *_ in inputs:
        if not subject.config.get("summary_aql"):
            for item in summary_rows(subject, offense, rows):
                policy = subject.config.get("name") or values.get("policy") or item["탐지정책"]
                daily[item["탐지일"], policy] += item["탐지건수"]
        else:
            custom.extend({"Offense": offense.id, **{k:v for k,v in item.items() if not position_field(k)}}
                          for item in summary_rows(subject, offense, rows))
    return [{"탐지일": day, "탐지정책": policy, "탐지건수": count}
            for (day, policy), count in sorted(daily.items())] + custom


def grid(headers, rows):
    cells = 'style="padding:9px;border:1px solid #d9e2ec;text-align:left"'
    head = "".join(f'<th {cells}>{escape(str(key))}</th>' for key in headers)
    body = "".join("<tr>" + "".join(f'<td {cells}>{escape(str(value))}</td>' for value in row)
                   + "</tr>" for row in rows)
    return f'<table width="100%" cellspacing="0" style="border-collapse:collapse"><tr bgcolor="#edf3fa">{head}</tr>{body}</table>'


def report(values, body, summaries, options):
    heading = escape(options.get("heading", "정보보안 이상행위 소명 요청"))
    intro = escape(options.get("intro", "안녕하세요. 아래 탐지 내역을 확인하고 회신 부탁드립니다."))
    signature = escape(options.get("signature", "정보보호팀"))
    fields = {"시스템":"service", "탐지 정책":"policy", "사용자 ID":"user_id", "이름":"user_name",
              "부서":"department", "회신 기한":"deadline"}
    person = grid(["항목", "내용"], [[key, values[name] or "—"] for key, name in fields.items()])
    headers = list(dict.fromkeys(k for item in summaries for k in item))
    table = grid(headers, [[item.get(key, "") for key in headers] for item in summaries])
    return f"""
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"
 style="max-width:680px;background:#ffffff;color:#182b41;font:14px/1.6 Arial,Malgun Gothic,sans-serif">
<tr><td bgcolor="#193551" style="padding:22px;color:#ffffff">
<small>INFORMATION SECURITY</small><h2 style="margin:6px 0">{heading}</h2>내부정보 보호 및 이상행위 점검</td></tr>
<tr><td style="padding:20px">{intro}
<h3>01. 탐지 대상 정보</h3>{person}
<h3>02. 탐지 요약</h3><p>총 탐지 건수: {escape(str(values["count"]))}건</p>{table}
<h3>03. 소명 요청사항</h3>{body}
<p>회신 기한　{escape(values["deadline"] or "미지정")}</p>
<p style="border-top:1px solid #d9e2ec;padding-top:12px">{signature}</p></td></tr></table>"""


def build(root, inputs, profile, mask=()):
    templates = root.review.get("templates", {})
    draft = root.review.get("draft", {})
    rows = [r for item in inputs for r in item[3]]
    raw_keys = sorted({k for r in rows for k in r.payload if k != VERIFIED_SCOPE and not position_field(k)})
    by_offense = {offense.id: {"offense_id": offense.id, "detected_at": offense.detected_at.isoformat()}
                  for _, offense, *_ in inputs}
    summaries = summaries_for(inputs)
    profile = {k:v for k,v in profile.items() if not position_field(k)}
    values = {**inputs[0][4], **profile, "case_id": f"QRM-{root.offense_id}-{root.id}",
              "deadline": draft.get("deadline", ""), "count": len(rows),
              "detected_at": kst(inputs[0][1].detected_at.isoformat()),
              "offense_id": ", ".join(map(str, by_offense))}
    values = {k:v for k,v in values.items() if not position_field(k)}
    if mask:
        keys = {k.casefold().removeprefix("log.") for k in mask}
        mask = keys | {k for k in [*raw_keys,*values,*(k for item in summaries for k in item)] if k.casefold() in keys}
        for s,*_ in inputs:
            if s.config.get("field_mapping",{}).get("department") in mask:
                mask.add("department")
            for field in s.config.get("aggregation",{}).get("summary_schema",[]):
                if field["key"] in mask:
                    mask.add(field.get("label",field["key"]))
        rows = [SimpleNamespace(offense_id=r.offense_id, payload={k:"***" if k in mask else v for k,v in r.payload.items()}) for r in rows]
        summaries = [{k:"***" if k in mask and k!="Offense" else v for k,v in s.items()} for s in summaries]
        for key in mask:
            if key in values:
                values[key] = "***"
    for key in raw_keys:
        values["log." + key] = " · ".join(dict.fromkeys(str(r.payload[key]) for r in rows if r.payload.get(key) is not None))
    values["summary"] = render(templates.get("summary", {}).get("body_template", "{{count}}건"), values)
    mail = templates.get("mail", {})
    subject = render(draft.get("subject", mail.get("subject_template", "[정보보호] 이상행위 소명 요청")), values)
    if "\n" in subject or "\r" in subject:
        raise HTTPException(422, "메일 제목은 한 줄만 입력하세요.")
    text = draft.get("body", mail.get("body_template", "<p>업무 목적과 발생 사유를 작성하여 회신해 주세요. 상세 내역은 첨부파일을 참고해 주세요.</p>"))
    body = render(text, values, escape_values=True)
    excel = SimpleNamespace(**templates.get("excel", {
        "columns": [{"label": key, "variable": "log." + key} for key in raw_keys],
        "options": {"sheet":"상세 내역", "filter":True, "filename":"상세_탐지내역.xlsx"},
    }))
    if getattr(excel,"id",None) == 0 and not excel.columns:
        excel.columns = default_template("excel",raw_keys).columns
    if root.review.get("excel_override") is not None:
        excel.columns = root.review["excel_override"]
    excel.columns = position_columns(excel.columns) or default_template("excel", raw_keys).columns
    if not getattr(excel,"id",None) and not root.review.get("excel_override"):
        excel.columns = [{"label":"발생일시","variable":"log.devicetime","format":"kst","width":24}
                         if "devicetime" in raw_keys else {"label":"탐지정책","variable":"policy","width":28}]
    if mask:
        by_offense = {i:{k:"***" if k in mask else v for k,v in data.items()} for i,data in by_offense.items()}
    output = excel_rows(excel, rows, values, raw_keys, by_offense=by_offense)
    result = {"id": root.id, "version": root.review["version"], "templates": version_label(templates),
              "detected_count": len(rows),
              "recipient": draft.get("recipient", ""), "cc": draft.get("cc",""),
              "subject": subject, "body": text, "subject_template": draft.get("subject", mail.get("subject_template", subject)),
              "deadline": values["deadline"], "html": report(values, body, summaries, mail.get("options", {})), "summary": summaries,
              "excel": {"filename": excel.options.get("filename", "상세_탐지내역.xlsx"),
                        "headers": [c["label"] for c in excel.columns], "rows": output[:100], "count": len(output)}}
    # 초안은 열어 둘 수 있어야 누락된 변수를 담당자가 수정할 수 있다.
    from .api.v1.templates import VARIABLE
    referenced = {m.group(1) for src in (result["subject_template"], text, templates.get("summary", {}).get("body_template",""))
                  for m in VARIABLE.finditer(src)}
    result["missing"] = sorted(k for k in referenced if not position_field(k) and (values.get(k) is None or not str(values[k]).strip()
                               or (k.startswith("log.") and any(r.payload.get(k[4:]) is None for r in rows))))
    return result, excel, output
