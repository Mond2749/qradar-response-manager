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


class QueryError(ValueError):
    pass


def checked_id(value):
    if not isinstance(value, str) or not UID.fullmatch(value):
        raise QueryError("사용자 ID가 없거나 허용된 형식이 아닙니다.")
    return value


def render(config, event, sources, stage, user=None, start=None, end=None):
    template = config["aql"] if stage == "logs" else (
        config["identity_aql"] if config["identity_mode"] == "custom" else EVENTS
    )
    text = " ".join(template.split())
    match = SELECT.fullmatch(text.removesuffix(WINDOW).strip())
    if not match or not text.endswith(WINDOW):
        raise QueryError("SELECT … FROM events WHERE 조건 및 START/STOP 기간 변수가 필요합니다.")
    if not sources or any(type(x) is not int or x <= 0 for x in [event["id"], *sources]):
        raise QueryError("Offense와 로그소스 ID를 확인하세요.")
    anchor = datetime.fromisoformat(event["start_time"])
    if bool(start) != bool(end):
        raise QueryError("조회 시작과 종료를 함께 지정하세요.")
    if not start:
        end = anchor
        start = end - timedelta(minutes=config["minutes"])
    if not start.tzinfo or not end.tzinfo or not timedelta(0) < end - start <= timedelta(minutes=config["minutes"]):
        raise QueryError("시간대 또는 정책의 최대 조회 기간을 확인하세요.")
    values = {
        "offense_id": str(event["id"]), "logsource_ids": ", ".join(map(str, sources)),
        "start_time": start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "end_time": end.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }
    scoped = False
    selected = set(sources)
    for part in re.split(r"\s+AND\s+", match[1], flags=re.I):
        if SCOPE.fullmatch(part):
            scoped = True
        elif m := USER.fullmatch(part):
            if stage != "logs" or m[1].strip('"') != config["user_id_field"]:
                raise QueryError("대상자 비교 필드와 정책 식별 필드가 다릅니다.")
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
        else:
            raise QueryError("허용되지 않은 조건 또는 변수입니다.")
    mode = config["query_mode"] if stage == "logs" else "offense"
    if (mode == "offense" or "user_id" not in values) and not scoped:
        raise QueryError("Offense ID 조건이 필요합니다.")
    if mode == "user" and "user_id" not in values:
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
    return result, sorted(selected), values.get("user_id"), start, end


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
    from .qradar.live import RemoteError
    began = monotonic()
    key = None
    if not preview:
        log.event("aql","SEARCH",state="BEGIN",policy_id=config.get("id"),masked=True)
    query = ""
    rows = []
    status = "완료"
    try:
        query, selected, uid, start, end = render(config, event, sources, stage, user, start, end)
        if not preview:
            async with asyncio.timeout(config["timeout"]):
                key = await client.start_search(
                    event["id"], query, user_id=uid, source_ids=selected, rule_ids=rules,
                    start=start, end=end, anchor=event["start_time"], plan=config, event=event, stage=stage,
                )
                while (state := await client.search_status(key)) in ("WAITING", "RUNNING"):
                    await asyncio.sleep(0.01)
                if state == "TIMEOUT":
                    raise TimeoutError
                if state != "COMPLETED":
                    raise QueryError("조회 실패")
                while True:
                    page = await client.search_result(key, offset=len(rows), limit=2)
                    if page.state != "complete":
                        raise QueryError("조회 실패")
                    if len(rows) + len(page.rows) > config["max_rows"]:
                        raise QueryError("최대 결과 건수 초과")
                    source_field = config.get("field_mapping", {}).get("logsource_id", "logsourceid")
                    for row in page.rows:
                        source_id = row.get(source_field)
                        if isinstance(source_id, str) and source_id.isdecimal():
                            source_id = int(source_id)
                        if (row.get("offense_id") != event["id"] or source_id not in selected
                                or row.get("rule_id") not in rules
                                or (uid and (row.get("user_id") not in (None, uid)
                                             or row.get(config["user_id_field"]) != uid))):
                            raise QueryError("대상자 또는 탐지 범위 불일치")
                        rows.append({**row, "logsourceid": source_id})
                    if len(page.rows) < 2:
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
    return {"query": query, "rows": rows, "elapsed_ms": elapsed, "status": "미리보기" if preview else status}
