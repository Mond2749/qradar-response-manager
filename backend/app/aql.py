"""Mock과 연동 시험에서 허용하는 제한된 SELECT 문법과 조회 범위 검증."""
import asyncio
import ipaddress
import re
from datetime import datetime, timedelta, timezone
from time import monotonic

from .models import Execution

WINDOW = "START '{{start_time}}' STOP '{{end_time}}'"
EVENTS = "SELECT * FROM events WHERE INOFFENSE({{offense_id}}) " + WINDOW
BY_USER = """SELECT * FROM events WHERE logsourceid IN ({{logsource_ids}}) AND "user_id" = '{{user_id}}' """ + WINDOW
UID = re.compile(r"[A-Za-z0-9_@.-]{1,128}")
IDENTIFIER = r'(?:"[\w .-]+"|[a-zA-Z_]\w*)'
COLUMN = rf'(?:{IDENTIFIER}|UTF8\(\s*payload\s*\))(?:\s+AS\s+{IDENTIFIER})?'
SELECT = re.compile(rf'SELECT\s+(?:DISTINCT\s+)?(?:\*|{COLUMN}(?:\s*,\s*{COLUMN})*)\s+FROM\s+events\s+WHERE\s+(.+)', re.I)
SCOPE = re.compile(r"INOFFENSE\(\s*{{offense_id}}\s*\)", re.I)
USER = re.compile(r"""("[\w .-]+"|[a-zA-Z_]\w*)\s*=\s*'{{user_id}}'""")
SOURCE = re.compile(r'logsourceid\s*(?:=\s*({{logsource_id}}|\d+)|IN\s*\(\s*({{logsource_ids}}|\d+(?:\s*,\s*\d+)*)\s*\))', re.I)
IP = re.compile(r"sourceip\s*=\s*'{{source_ip}}'", re.I)

POLICY_MODE = "policy_user"
KST = timezone(timedelta(hours=9))


def period_mode(config):
    return config.get("aggregation", {}).get("period_mode", "rolling")


def batch_options(aggregation):
    offset = aggregation.get("business_days_back", 0)
    grace = aggregation.get("late_minutes", 0)
    if type(offset) is not int or offset not in (0, 1) or type(grace) is not int or not 0 <= grace <= 1440:
        raise QueryError("업무일은 당일 또는 전일, 지연 수신은 0~1440분 정수로 설정하세요.")
    return offset, grace


def day_bounds(anchor):
    midnight = anchor.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc), (midnight + timedelta(days=1)).astimezone(timezone.utc)
LITERAL = r"(?:[0-9]{1,18}|'[\w .:/@+-]{1,150}')"
STATIC = re.compile(rf"({IDENTIFIER})\s*(?:=\s*({LITERAL})|IN\s*\(\s*({LITERAL}(?:\s*,\s*{LITERAL})*)\s*\))", re.I)
BLOCKED_FILTERS = {"logsourceid","offense_id","rule_id","starttime","endtime","devicetime","eventcount",
                   "username","user_id","user_name","sourceip","destinationip","sourceport","destinationport",
                   "domainid","policy_id","service_id", "_qrm_verified_scope"}


def policy_filters(config, text=None):
    text = " ".join((text or config["aql"]).split())
    match = SELECT.fullmatch(text.removesuffix(WINDOW).strip())
    if not match or text.upper().startswith("SELECT DISTINCT "):
        raise QueryError("정책 전체 조회는 중복 제거 없는 SELECT 원본 행이 필요합니다.")
    where = re.split(r"\s+ORDER\s+BY\s+", match[1], maxsplit=1, flags=re.I)[0]
    filters = []
    source_condition = False
    forbidden = BLOCKED_FILTERS | {config["user_id_field"].casefold(), config["user_name_field"].casefold()}
    for part in re.split(r"\s+AND\s+", where, flags=re.I):
        if SCOPE.fullmatch(part):
            raise QueryError("정책 전체 조회 Raw AQL에서는 INOFFENSE 조건을 제거하세요.")
        if SOURCE.fullmatch(part):
            source_condition = True
            continue
        if USER.fullmatch(part):
            continue
        if IP.fullmatch(part):
            raise QueryError("정책 전체 조회는 사번·업무 조건·로그소스·기간을 사용합니다.")
        m = STATIC.fullmatch(part)
        if not m:
            raise QueryError("정책 조건은 필드 = 값 또는 IN (값, 값)만 지원합니다.")
        name = m[1].strip('"')
        if name.casefold() in forbidden:
            raise QueryError("다운로드/조회 행위를 구분하는 업무 조건 필드가 필요합니다.")
        vals = [m[2]] if m[2] else re.split(r"\s*,\s*", m[3])
        filters.append((name, [v[1:-1] if v.startswith("'") else int(v) for v in vals]))
    if not filters:
        # A dedicated source is an administrator's explicit policy declaration.
        # Bind it to the complete configured source set, never automatically
        # inherit permission when additional sources are later mapped.
        dedicated = config.get("aggregation", {}).get("dedicated_source_ids", [])
        configured = config.get("source_ids", [])
        if (not isinstance(dedicated, list) or not dedicated
                or any(type(sid) is not int or sid <= 0 for sid in dedicated)
                or len(set(dedicated)) != len(dedicated)
                or set(dedicated) != set(configured) or not source_condition):
            raise QueryError("정책 전체 조회에는 실제 업무 조건 또는 선택한 업무 전용 로그소스 ID 지정이 필요합니다.")
    return filters


def match_filter(row, filters):
    for field, allowed in filters:
        actual = field_value(row, field)
        # Match typed values without broad coercion of user-defined strings.
        if not any((type(v) is int and (type(actual) is int and actual == v or isinstance(actual,str)
                       and actual == str(v))) or (isinstance(v,str) and isinstance(actual,str) and actual == v) for v in allowed):
            return False
    return True


def validate_policy_mode(config, event, sources, rules):
    if config.get("identity_mode") != "field" or config.get("offense_field") != "offense_source":
        raise QueryError("정책 전체 조회는 Offense 필드 사용자 식별 방식이 필요합니다.")
    if not config.get("source_ids") or not set(sources) <= set(config["source_ids"]):
        raise QueryError("정책 전체 조회는 명시적으로 등록된 업무 로그소스가 필요합니다.")
    if set(rules) != {r["id"] for r in event["rules"]}:
        raise QueryError("룰 제외/분할 정책에서는 전체 조회 범위를 확장할 수 없습니다.")
    if config.get("field_mapping",{}).get("rule_id"):
        raise QueryError("명시적 원본 룰 매핑과 정책 전체 조회는 함께 사용할 수 없습니다.")
    if config.get("summary_aql","").strip():
        raise QueryError("정책 전체 조회는 기본 일자별 Raw 요약을 사용합니다. Summary AQL을 비워주세요.")


class QueryError(ValueError):
    pass


def checked_id(value):
    if type(value) is int:
        value = str(value)
    if isinstance(value, str):
        value = value.strip()
        if len(value) >= 2 and value[0] in ('"', "'") and value[-1] == value[0]:
            value = value[1:-1]
    if not isinstance(value, str) or not UID.fullmatch(value):
        raise QueryError("사용자 ID가 없거나 허용된 형식이 아닙니다.")
    return value


def field_value(row, field):
    """Exact/unique case-insensitive field resolution; never guess another field."""
    keys = [k for k in row if isinstance(k, str) and k.casefold() == field.casefold()]
    if not keys:
        return None
    if any(row[k] != row[keys[0]] for k in keys):
        raise QueryError(f"필드 이름 충돌 · {field}")
    return row[field] if field in row else row[keys[0]]


def numeric_id(value):
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal() and len(value.strip()) <= 20:
        value = int(value.strip())
    return value if type(value) is int and value > 0 else None


VERIFIED_SCOPE = "_qrm_verified_scope"


def row_scope(row):
    return row.get(VERIFIED_SCOPE, row)


def scope_matches_plan(row, plan):
    scope = row_scope(row)
    if plan.get("query_mode") == POLICY_MODE:
        return (VERIFIED_SCOPE in row and scope.get("scope_type") == "policy_user"
                and scope.get("policy_id") == plan.get("id") and scope.get("service_id") == plan.get("service_id")
                and scope.get("logsourceid") in plan.get("sources", [])
                and match_filter(row, policy_filters(plan)))
    return [scope.get("rule_id"), scope.get("logsourceid")] in plan.get("pairs", [])


def real_row(row, config, event, selected, rules, stage, uid, index, test, start=None, end=None):
    """Keep original Ariel columns; record application-verified scope separately."""
    mapping = config.get("field_mapping", {})
    source_field = mapping.get("logsource_id") or "logsourceid"
    def fail(code, detail):
        raise QueryError(f"Raw AQL [{code}] · {index}번째 행 · {detail}")
    if VERIFIED_SCOPE in row:
        fail("RESERVED_FIELD", "예약 필드 포함")
    policy_mode = config.get("query_mode") == POLICY_MODE and stage in ("logs","evidence")
    offense = field_value(row, "offense_id")
    if not (policy_mode and stage == "logs") and offense is not None and numeric_id(offense) != event["id"]:
        fail("OFFENSE_MISMATCH", "Offense ID 불일치")
    raw_source = field_value(row, source_field)
    native_source = field_value(row, "logsourceid")
    # A mapped alias may be absent in a real SELECT * result. Native ID is
    # authoritative when no alias is returned; conflicting aliases still fail.
    source_id = numeric_id(raw_source if raw_source is not None else native_source)
    if raw_source is not None and native_source is not None and (source_id is None or numeric_id(native_source) != source_id):
        fail("SOURCE_CONFLICT", f"{source_field} / logsourceid 불일치")
    if source_id is None and (stage != "identity" or raw_source is not None or native_source is not None):
        fail("SOURCE_MISSING", f"{source_field} / logsourceid 누락 또는 잘못된 형식")
    if source_id is not None and source_id not in selected:
        fail("SOURCE_MISMATCH", f"로그소스 불일치 · 실제 {source_id} / 허용 {', '.join(map(str, selected))}")
    try:
        actual_uid = checked_id(field_value(row, config["user_id_field"]))
    except QueryError:
        fail("USER_FIELD", f"ID 필드 {config['user_id_field']} 누락 또는 형식 오류")
    if uid is not None and actual_uid != uid:
        fail("USER_MISMATCH", f"대상자 불일치 · 비교 필드 {config['user_id_field']}")
    if stage == "identity":
        return row

    if policy_mode:
        if uid is None or numeric_id(native_source) != source_id:
            fail("SOURCE_MISSING", "정책 전체 조회에서는 사용자 조건 및 실제 logsourceid 반환이 필요합니다")
        if not match_filter(row, policy_filters(config)):
            fail("POLICY_FILTER_MISMATCH", "다운로드/조회 조건 필드 누락 또는 불일치")
        received = field_value(row,"starttime")
        device = field_value(row,mapping.get("event_time") or "devicetime")
        try:
            if type(received) not in (int,float) or type(device) not in (int,float) or min(received,device)<=0:
                raise ValueError
            received = datetime.fromtimestamp(received/1000,timezone.utc)
            device_time = datetime.fromtimestamp(device/1000,timezone.utc)
            if period_mode(config) == "day_kst":
                native_device = field_value(row, "devicetime")
                if type(native_device) not in (int, float) or native_device != device:
                    fail("DEVICE_TIME", "당일 조회에는 실제 devicetime 반환이 필요합니다")
                if not start or not end or not start <= device_time < start + timedelta(days=1):
                    fail("DEVICE_DAY_MISMATCH", "devicetime이 탐지일(KST) 범위 밖입니다")
            if not start or not end or not start <= received < end:
                fail("WINDOW_MISMATCH", "QRadar 수신 시간(starttime)이 승인된 조회 기간 밖입니다")
        except QueryError:
            raise
        except (ValueError,OverflowError,OSError):
            fail("DEVICE_TIME", "starttime 및 devicetime 밀리초 필드가 필요합니다")
        # This is an application association, not a claim of CRE membership.
        return {**row, VERIFIED_SCOPE:{"offense_id":event["id"], "rule_id":None,
                "logsourceid":source_id, "policy_id":config.get("id"), "service_id":config.get("service_id"),
                "user_id":actual_uid, "scope_type":"policy_user" if stage=="logs" else "offense_evidence"}}

    pairs = config.get("pairs", [])
    rule_field = mapping.get("rule_id") or "rule_id"
    raw_rule = field_value(row, rule_field)
    rid = numeric_id(raw_rule)
    if rid is not None and rid in rules and (not pairs or [rid, source_id] in pairs):
        pass
    elif [None, source_id] in pairs and (raw_rule is None or (
            config.get("description_keywords") and not config.get("rule_ids")
            and not mapping.get("rule_id")
            and set(rules) == {r["id"] for r in event["rules"]})):
        # In a Description-only plan, an incidental event rule field is not
        # evidence of CRE attribution. Keep it raw, without inventing a rule.
        rid = None
    elif raw_rule is None:
        candidates = [r["id"] for r in event["rules"] if r["source_id"] in (None, source_id)]
        if len(candidates) != 1 or candidates[0] not in rules or (pairs and [candidates[0], source_id] not in pairs):
            fail("RULE_MISSING", "원본 룰 범위를 확인할 수 없습니다")
        rid = candidates[0]
    else:
        fail("RULE_MISMATCH", "원본 룰 범위 불일치")
    if stage == "logs" and not test:
        device_field = mapping.get("event_time") or "devicetime"
        device = field_value(row, device_field)
        try:
            if type(device) not in (int, float) or device <= 0:
                raise ValueError
            datetime.fromtimestamp(device / 1000, timezone.utc)
        except (ValueError, OverflowError, OSError):
            fail("DEVICE_TIME", f"{device_field} 누락 또는 밀리초 형식 오류")
    scope = {"offense_id": event["id"], "rule_id": rid, "logsourceid": source_id, "user_id": actual_uid,
             "policy_id": config.get("id"), "service_id": config.get("service_id")}
    return {**{k:scope[k] for k in ("offense_id","rule_id","logsourceid")}, **row, VERIFIED_SCOPE:scope}


def render(config, event, sources, stage, user=None, start=None, end=None):
    if stage == "summary":
        from .mock_query import projection, summary_spec
        spec, _, _ = summary_spec(config, " ".join(config["summary_aql"].split()))
        raw = {**config, "query_mode":"offense", "aql":"SELECT * FROM events WHERE " + spec[2] + " " + WINDOW}
        query, selected, uid, start, end = render(raw, event, sources, "logs", user, start, end)
        return projection(spec, query), selected, uid, start, end
    template = config["aql"] if stage in ("logs","evidence") else (
        config["identity_aql"] if config["identity_mode"] == "custom" else EVENTS
    )
    text = " ".join(template.split())
    expanded = config.get("query_mode")==POLICY_MODE and stage in ("logs","evidence")
    if expanded:
        validate_policy_mode(config,event,sources,config.get("rules", [r["id"] for r in event["rules"]]))
        policy_filters(config,text)
        expected = checked_id(event.get("offense_source"))
        if user is not None and checked_id(user) != expected:
            raise QueryError("Offense Source와 조회 대상자 불일치")
        user = expected
    elif stage == "evidence":
        raise QueryError("비교 조회는 정책 전체 조회에만 지원됩니다.")
    # An Offense-scoped policy may omit the time clause. Never accept arbitrary
    # time literals, comments, or an unbounded query.
    if SELECT.fullmatch(text) and not re.search(r"\b(?:START|STOP|LAST|TIMES)\b", text, re.I):
        where = re.split(r"\s+ORDER\s+BY\s+", SELECT.fullmatch(text)[1], maxsplit=1, flags=re.I)[0]
        if expanded or any(SCOPE.fullmatch(part) for part in re.split(r"\s+AND\s+", where, flags=re.I)):
            text += " " + WINDOW
    if text.casefold().endswith(WINDOW.casefold()):
        text = text[:-len(WINDOW)] + WINDOW
    match = SELECT.fullmatch(text.removesuffix(WINDOW).strip())
    if not match or not text.endswith(WINDOW):
        raise QueryError("SELECT … FROM events WHERE 조건 및 START/STOP 기간 변수가 필요합니다.")
    if not sources or any(type(x) is not int or x <= 0 for x in [event["id"], *sources]):
        raise QueryError("Offense와 로그소스 ID를 확인하세요.")
    anchor = datetime.fromisoformat(event["start_time"])
    if bool(start) != bool(end):
        raise QueryError("조회 시작과 종료를 함께 지정하세요.")
    daily = period_mode(config) == "day_kst"
    if daily:
        if not expanded or config["minutes"] != 1440 + batch_options(config["aggregation"])[1] or not anchor.tzinfo:
            raise QueryError("탐지일 당일 조회는 사용자·정책 전체 조회 및 1440분 설정이 필요합니다.")
        if config.get("field_mapping", {}).get("event_time", "devicetime").casefold() != "devicetime":
            raise QueryError("탐지일 당일 조회에서는 실제 devicetime 필드를 사용하세요.")
        offset, grace = batch_options(config["aggregation"])
        fixed_start, device_end = day_bounds(anchor - timedelta(days=offset))
        fixed_end = device_end + timedelta(minutes=grace)
        if start is not None and (start != fixed_start or end != fixed_end):
            raise QueryError("탐지일 당일 조회의 기간은 변경할 수 없습니다.")
        start, end = fixed_start, fixed_end
    if not start:
        # Cover offense creation and known subsequent activity, with a bounded
        # policy window. Refuse rather than silently clipping a long offense.
        end = anchor
        if event.get("last_persisted_time") is not None or event.get("last_updated_time") is not None:
            from .classification import offense_timestamp
            for key in ("last_persisted_time", "last_updated_time"):
                try:
                    end = max(end, datetime.fromisoformat(offense_timestamp(event.get(key))))
                    break
                except (ValueError, TypeError, OverflowError, OSError):
                    pass
        # STOP is exclusive; include the last known minute, with explicit UTC.
        end = end.astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=1)
        start = end - timedelta(minutes=config["minutes"])
        if start > anchor:
            raise QueryError("Offense 활동 기간이 정책 조회 한도를 초과합니다. 조회 기간을 늘리세요.")
    if not start.tzinfo or not end.tzinfo or not start < end:
        raise QueryError("시간대 또는 정책의 최대 조회 기간을 확인하세요.")
    # IBM documents minute-precision UTC suffix; render the effective interval
    # explicitly, never depend on the console's local timezone.
    start = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    end = end.astimezone(timezone.utc)
    if end.second or end.microsecond:
        end = end.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if not timedelta(0) < end - start <= timedelta(minutes=config["minutes"]):
        raise QueryError("시간대 또는 정책의 최대 조회 기간을 확인하세요.")
    values = {
        "offense_id": str(event["id"]), "logsource_ids": ", ".join(map(str, sources)),
        "start_time": start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%MZ"),
        "end_time": end.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%MZ"),
    }
    scoped = False
    selected = set(sources)
    parts = re.split(r"\s+ORDER\s+BY\s+", match[1], maxsplit=1, flags=re.I)
    if len(parts) == 2:
        order = parts[1].split(",")
        if len(order) > 5 or any(not re.fullmatch(rf"\s*{IDENTIFIER}(?:\s+(?:ASC|DESC))?\s*", item, re.I) for item in order):
            raise QueryError("ORDER BY 필드 형식 오류")
    for part in re.split(r"\s+AND\s+", parts[0], flags=re.I):
        if SCOPE.fullmatch(part):
            scoped = True
        elif m := USER.fullmatch(part):
            if stage not in ("logs","evidence") or m[1].strip('"') != config["user_id_field"]:
                raise QueryError("대상자 비교 필드와 정책 식별 필드가 다릅니다.")
            if user is None and config.get("identity_mode") == "field":
                user = event.get(config.get("offense_field", "offense_source"))
            values["user_id"] = checked_id(user)
        elif m := SOURCE.fullmatch(part):
            token = m[1] or m[2]
            if token == "{{logsource_id}}":
                if len(sources) != 1:
                    raise QueryError("복수 로그소스에는 logsource_ids를 사용하세요.")
                values["logsource_id"] = str(sources[0])
            elif token != "{{logsource_ids}}":
                if not re.fullmatch(r"\d{1,10}(?:\s*,\s*\d{1,10})*", token):
                    raise QueryError("로그소스 ID 형식 오류")
                ids = set(map(int, token.split(",")))
                if not ids <= set(sources):
                    raise QueryError("정책 범위 밖의 로그소스입니다.")
                selected &= ids
        elif IP.fullmatch(part):
            try:
                address = event.get("source_ip")
                if not isinstance(address, str) or "%" in address:
                    raise ValueError
                values["source_ip"] = str(ipaddress.ip_address(address))
            except ValueError:
                raise QueryError("출발지 IP를 확인하세요.")
        elif expanded and STATIC.fullmatch(part):
            pass  # static filter grammar and actual field matching are enforced separately
        else:
            raise QueryError("허용되지 않은 조건 또는 변수입니다.")
    mode = config["query_mode"] if stage in ("logs","evidence") else "offense"
    if (mode == "offense" or "user_id" not in values) and not scoped:
        raise QueryError("Offense ID 조건이 필요합니다.")
    if mode in ("user", POLICY_MODE) and "user_id" not in values:
        raise QueryError("사용자 ID 일치 조건이 필요합니다.")
    if not selected:
        raise QueryError("일치하는 로그소스가 없습니다.")
    def substitute(m):
        if m[1] not in values:
            raise QueryError("필수 변수 값이 없습니다.")
        return values[m[1]]
    result = re.sub(r"{{(\w+)}}", substitute, text)
    if "{" in result or "}" in result:
        raise QueryError("잘못된 변수입니다.")
    if daily:
        before, _, window = result.rpartition(" START ")
        order = re.search(r"\s+ORDER\s+BY\s+", before, re.I)
        pos = order.start() if order else len(before)
        result = (f"{before[:pos]} AND devicetime >= {int(start.timestamp()*1000)}"
                  f" AND devicetime < {int(device_end.timestamp()*1000)}{before[pos:]} START {window}")
    if not scoped and (not expanded or stage == "evidence"):
        before, _, window = result.rpartition(" START ")
        order = re.search(r"\s+ORDER\s+BY\s+", before, re.I)
        pos = order.start() if order else len(before)
        result = f"{before[:pos]} AND INOFFENSE({event['id']}){before[pos:]} START {window}"
    return result, sorted(selected), values.get("user_id"), start, end


def bounded_query(query, sources, limit):
    if not sources or any(type(source) is not int or source <= 0 for source in sources):
        raise QueryError("로그소스 ID를 확인하세요.")
    if type(limit) is not int or limit <= 0:
        raise QueryError("조회 건수 제한을 확인하세요.")
    before, separator, window = query.rpartition(" START ")
    if not separator or " STOP " not in window:
        raise QueryError("AQL 조회 기간을 확인하세요.")
    suffix = re.search(r"\s+(?:GROUP\s+BY|ORDER\s+BY)\s+", before, re.I)
    position = suffix.start() if suffix else len(before)
    return f"{before[:position]} AND logsourceid IN ({', '.join(map(str, sources))}){before[position:]} LIMIT {limit} START {window}"


async def execute(db, client, config, event, sources, rules, stage="logs", user=None,
                  start=None, end=None, preview=False, test=False):
    from . import diagnostics as log
    token = log.SEARCH.set(log.new_id())
    try:
        return await _execute(db,client,config,event,sources,rules,stage,user,start,end,preview,test)
    finally:
        log.SEARCH.reset(token)


async def _execute(db,client,config,event,sources,rules,stage,user,start,end,preview,test):
    from . import diagnostics as log
    from .qradar.live import PENDING, RemoteError
    began = monotonic()
    key = None
    if not preview:
        log.event("aql","SEARCH",state="BEGIN",policy_id=config.get("id"),masked=True)
    query = ""
    rows = []
    status = "완료"
    try:
        query, selected, uid, start, end = render(config, event, sources, stage, user, start, end)
        if config.get("query_mode")==POLICY_MODE and stage in ("logs","evidence"):
            validate_policy_mode(config,event,selected,rules)
            if not preview and getattr(getattr(client,"options",None),"mode",None)!="real":
                raise QueryError("정책 전체 조회는 Real 모드 검증이 필요합니다. Mock 결과를 실제 비교로 표시하지 않습니다.")
        if not preview:
            timeout = min(config["timeout"],getattr(getattr(client,"options",None),"search_timeout",120))
            async with asyncio.timeout(timeout):
                key = await client.start_search(
                    event["id"], query, user_id=uid, source_ids=selected, rule_ids=rules,
                    start=start, end=end, anchor=event["start_time"], plan=config, event=event, stage=stage,
                    fetch_all=not test and getattr(getattr(client,"options",None),"mode",None)=="real",
                )
                while (state := await client.search_status(key)) in PENDING:
                    await asyncio.sleep(0.5 if getattr(client, "options", None) else 0.01)
                if state == "TIMEOUT":
                    raise TimeoutError
                if state != "COMPLETED":
                    raise QueryError("조회 실패")
                size = min(100, getattr(getattr(client,"options",None),"max_rows",2))
                while True:
                    page = await client.search_result(key, offset=len(rows), limit=size)
                    if page.state != "complete":
                        raise QueryError("조회 실패")
                    if len(rows) + len(page.rows) > config["max_rows"]:
                        raise QueryError("최대 결과 건수 초과")
                    mapping = config.get("field_mapping", {})
                    source_field = mapping.get("logsource_id", "logsourceid")
                    real = getattr(getattr(client, "options", None), "mode", None) == "real"
                    for row in page.rows:
                        if real:
                            # Field identity mode also verifies the expected user
                            # when the AQL itself has no user predicate.
                            expected = uid
                            if expected is None and stage == "logs" and config.get("identity_mode") == "field":
                                expected = checked_id(event.get(config.get("offense_field", "offense_source")))
                            rows.append(real_row(row, config, event, selected, rules, stage, expected, len(rows)+1, test, start, end))
                            continue
                        source_id = numeric_id(row.get(source_field))
                        if (row.get("offense_id") != event["id"] or source_id not in selected
                                or row.get("rule_id") not in rules
                                or (uid and (row.get("user_id") not in (None, uid)
                                             or row.get(config["user_id_field"]) != uid))):
                            raise QueryError("대상자 또는 탐지 범위 불일치")
                        rows.append({**row, "logsourceid": source_id})
                    options = getattr(client,"options",None)
                    if options and options.mode=="real":
                        maximum = min(options.max_rows, config["max_rows"]) if test else config["max_rows"]
                        if page.total is None or page.total > maximum or len(rows) > maximum:
                            raise QueryError("조회 상한 또는 전체 결과 건수 확인 필요")
                        if len(rows) == page.total:
                            break
                    if len(page.rows) < size:
                        break
    except (QueryError, RemoteError, TimeoutError, KeyError) as error:
        message = str(error)
        status = "시간 초과" if isinstance(error, TimeoutError) or "시간 초과" in message else message
        rows = []
    finally:
        if key:
            if status == "시간 초과":
                try:
                    await client.cancel_search(key)
                    log.event("aql","CANCEL",state="OK",ariel_id=log.search_id(key))
                except (RemoteError, KeyError):
                    status = "시간 초과 · 검색 취소 실패"
                    log.event("aql","CANCEL","ERROR",state="FAIL",ariel_id=log.search_id(key))
            try:
                await client.cleanup_search(key)
                log.event("aql","CLEANUP",state="OK",ariel_id=log.search_id(key))
            except (RemoteError, KeyError):
                status = "검색 정리 실패" if status == "완료" else status + " · 검색 정리 실패"
                log.event("aql","CLEANUP","ERROR",state="FAIL",ariel_id=log.search_id(key))
    elapsed = round((monotonic() - began) * 1000)
    if not preview:
        log.query_end(log.query_outcome(None if status=="완료" else status), config.get("id"),len(rows),elapsed,key)
        db.add(Execution(offense_id=event["id"], policy_id=config.get("id"), user_id=user,
                         stage=("test-" if test else "") + stage, query=query, status=status,
                         count=len(rows), elapsed_ms=elapsed))
    if status != "완료":
        raise QueryError(status)
    return {"query": query, "rows": rows, "elapsed_ms": elapsed, "status": "미리보기" if preview else status, "start":start.isoformat(), "end":end.isoformat()}
