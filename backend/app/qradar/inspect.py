"""실제 응답의 값은 요청 범위 안에서만 사용한다."""
import hashlib
import json
from datetime import datetime, timezone
from time import monotonic

from .. import diagnostics as log
from ..aql import QueryError, bounded_query, render, field_value, numeric_id, checked_id
from .live import OFFENSES, RULES, SEARCHES, SOURCES, VERSIONS, RemoteError

PATHS = {"auth": VERSIONS, "offenses": OFFENSES, "rules": RULES, "sources": SOURCES, "ariel": SEARCHES}


def timestamp(value):
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()
        if isinstance(value, str):
            result = datetime.fromisoformat(value)
            if result.tzinfo:
                return result.isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    return None


def identifiers(items):
    if not isinstance(items, list):
        return []
    keys = [x.get("id") if isinstance(x, dict) else x for x in items]
    return list(dict.fromkeys(x for x in keys if type(x) is int and x > 0))


def normalize_offense(row):
    # 룰과 소스 배열의 인덱스를 이용해 임의로 연결하지 않는다.
    return {
        "offense_id": row.get("id") if type(row.get("id")) is int else None,
        "rule_ids": identifiers(row.get("rules")),
        "logsource_ids": identifiers(row.get("log_sources") if row.get("log_sources") is not None else
                                           row.get("logsource_ids") or row.get("log_source_ids")),
        "offense_source": "***" if row.get("offense_source") else None,
        "offense_type": row.get("offense_type") if type(row.get("offense_type")) is int or row.get("offense_type") == "mock_user" else None,
        "start_time": timestamp(row.get("start_time")),
        "last_updated_time": timestamp(row.get("last_updated_time")),
    }


def offense_scope_signature(row, normalized):
    rules = []
    for entry in row.get("rules") or []:
        item = entry if isinstance(entry, dict) else {"id": entry}
        rules.append({
            "id": item.get("id") if type(item.get("id")) is int else None,
            "name": item.get("name") if isinstance(item.get("name"), str) else None,
            "source_id": item.get("source_id") if type(item.get("source_id")) is int else None,
            "mock_default": item.get("mock_default") if type(item.get("mock_default")) is bool else None,
        })
    scope = {
        "normalized": normalized,
        "description": row.get("description") if isinstance(row.get("description"), str) else None,
        "source_ip": row.get("source_ip") if isinstance(row.get("source_ip"), str) else None,
        "rules": rules,
        "offense_source_hash": hashlib.sha256(str(row.get("offense_source")).encode()).hexdigest(),
        "last_persisted_time": row.get("last_persisted_time"),
    }
    encoded = json.dumps(scope, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf8")).hexdigest()


def structure(value, depth=0):
    if depth >= 6:
        return "…"
    if isinstance(value, dict):
        return {k: structure(v, depth + 1) for k, v in list(value.items())[:100]}
    if isinstance(value, list):
        return [structure(v, depth + 1) for v in value[:2]]
    return None if value is None else f"*** ({type(value).__name__})"


def mapped_rows(rows, policy, sources, requested, report):
    mapping = {"logsource_id": "logsourceid", **policy["field_mapping"], "user_id": policy["user_id_field"],
               "user_name": policy["user_name_field"]}
    report["mapping"] = [
        {"field": field, "column": key, "present": sum(field_value(r,key) is not None for r in rows)}
        for field, key in mapping.items()
    ]
    source = mapping["logsource_id"]
    subjects = {}
    for row in rows:
        uid, name = checked_id(field_value(row,mapping["user_id"])), field_value(row,mapping["user_name"])
        if not isinstance(name, str) or not name.strip():
            raise QueryError("대상자 식별 필드 누락 또는 형식 오류")
        if requested and requested != uid:
            raise QueryError("다른 대상자의 로그 혼입 · 처리 차단")
        if subjects.setdefault(uid, name) != name:
            raise QueryError("동일 사용자 ID의 이름 충돌 · 처리 차단")
        native = field_value(row,"logsourceid")
        alias = field_value(row,source)
        sid = numeric_id(alias if alias is not None else native)
        if sid not in sources or (native is not None and numeric_id(native) != sid):
            raise QueryError("로그소스 매핑 누락 또는 범위 불일치")
    report["subjects"] = len(subjects)


async def policy_search(client, options, policy, probe, authorize, expected=None):
    if not policy or not probe.offense_id:
        raise QueryError("정책과 Offense ID를 선택하세요.")
    raw = await client.get_event(probe.offense_id)
    if raw is None:
        raise RemoteError("Offense 없음")
    normalized = normalize_offense(raw)
    if not normalized["start_time"]:
        raise QueryError("Offense 발생 시간을 확인하세요.")
    if policy["minutes"] > options.max_minutes:
        raise QueryError("정책 조회 기간이 연동 설정 한도를 초과합니다.")
    from ..classification import normalize
    event = {**normalize(raw, allow_mock_default=options.mode == "mock"), "source_ip": probe.source_ip or raw.get("source_ip")}
    sources = authorize(raw, normalized, policy)
    if not sources:
        raise QueryError("Offense와 정책의 로그소스가 일치하지 않습니다.")
    query, selected, uid, _, _ = render(policy, event, sources, "logs", probe.user_id)
    if not uid and probe.user_id:
        raise QueryError("이 정책에는 User ID 조건이 없습니다. 입력을 비우거나 사용자 기반 정책을 선택하세요.")
    result_limit = min(policy["max_rows"], options.max_rows)
    timeout_seconds = min(policy["timeout"], options.search_timeout)
    current_scope = {
        "query": query,
        "source_ids": selected,
        "user_id": uid,
        "execution_query": bounded_query(query, selected, result_limit + 1),
        "max_rows": result_limit,
        "timeout_seconds": timeout_seconds,
        "offense_signature": offense_scope_signature(raw, normalized),
    }
    if expected and current_scope != expected:
        raise QueryError("미리보기 이후 AQL 또는 대상 범위가 변경됐습니다. 다시 미리보기 하세요.")
    result = await client.query_logs(event_id=str(event["id"]), aql=query, plan=policy, event=event,
                                     source_ids=sources, user_id=uid)
    if result.state != "complete":
        raise RemoteError("검색 시간 초과" if result.state == "timeout" else "Ariel 검색 실패")
    if len(result.rows) > min(policy["max_rows"], options.max_rows):
        raise QueryError("결과 제한 초과")
    return result.rows, selected, uid


async def inspect(client, options, probe, policy, authorize, expected=None):
    token = log.SEARCH.set(log.new_id() if probe.kind=="ariel" else "")
    try:
        if probe.kind=="ariel":
            log.event("aql","SEARCH",state="BEGIN",policy_id=probe.policy_id,masked=True)
        report = await _inspect(client,options,probe,policy,authorize,expected)
        code = log.query_outcome(report["error"])
        if probe.kind=="ariel":
            log.query_end(code,probe.policy_id,report["count"],report["elapsed_ms"],getattr(client,"last_key",None))
        if options.mode=="mock" or code=="MAPPING":
            log.event("qradar_api",code if code!="OK" else "PROBE","INFO" if report["success"] else "ERROR",
                      method="POST" if probe.kind=="ariel" else "GET",endpoint=PATHS[probe.kind],action=probe.kind,
                      mode=options.mode,version=options.version,count=report["count"],elapsed_ms=report["elapsed_ms"])
        return report
    finally:
        log.SEARCH.reset(token)


async def _inspect(client, options, probe, policy, authorize, expected=None):
    start = monotonic()
    path = PATHS[probe.kind]
    report = {"path": path, "success": False, "fields": [], "count": 0, "error": None}
    try:
        if probe.kind == "auth":
            rows = (await client.versions()).rows
            report["versions"] = [r.get("version") for r in rows if not r.get("removed") and isinstance(r.get("version"), str)]
        elif probe.kind == "offenses":
            if probe.offense_id:
                path += f"/{probe.offense_id}"
                row = await client.get_event(probe.offense_id)
                if not row:
                    raise RemoteError("Offense 없음")
                rows = (row,)
            else:
                rows = (await client.list_events()).rows[:min(5, options.max_rows)]
            report["normalized"] = [normalize_offense(r) for r in rows]
        elif probe.kind == "ariel":
            rows, selected, uid = await policy_search(client, options, policy, probe, authorize, expected)
        else:
            method = client.list_rules if probe.kind == "rules" else client.list_sources
            rows = (await method(probe.offset)).rows[:options.max_rows]
            report["items"] = [{"id": r["id"], "name": r["name"]} for r in rows
                               if type(r.get("id")) is int and 0 < r["id"] <= 2147483647
                               and isinstance(r.get("name"), str) and r["name"].strip()]
        report.update(count=len(rows), fields=sorted({k for row in rows for k in row}),
                      structure=structure(rows[0]) if rows else {})
        if probe.kind == "ariel":
            mapped_rows(rows, policy, selected, uid, report)
        report["success"] = True
    except (RemoteError, QueryError) as exc:
        report["error"] = str(exc)
    except (TypeError, KeyError, ValueError, OverflowError):
        report["error"] = "응답 필드 또는 값 형식 오류"
    report["elapsed_ms"] = round((monotonic() - start) * 1000)
    if options.mode == "mock":
        report.update(path=path, http_status=None, calls=[])
    else:
        report["calls"] = client.calls
        last = next((c for c in reversed(client.calls) if c["method"] == "GET"), None)
        if last and not client.failure and (client.path == last["path"] or last["path"].endswith("/results")):
            report.update(path=last["path"], http_status=last["status"])
        else:
            route, code = client.failure or (client.path or path, client.http_status)
            report.update(path=route, http_status=code)
    return report
