"""정책·Offense별 반환 행을 분리한다. 집계 결과끼리 재집계하지 않는다."""
from .aql import QueryError, render, checked_id, field_value, numeric_id, row_scope
from .mock_query import aggregate, summary_spec
from .qradar.mock import MockQRadarClient
from .qradar.live import RemoteError


def local_summary(plan, event, rows, uid):
    spec, groups, fields = summary_spec(plan, " ".join(plan["summary_aql"].split()))
    _, sources, *_ = render(plan, event, plan["sources"], "summary", uid)
    selected = [r for r in rows if r["logsourceid"] in sources and r[plan["user_id_field"]] == uid]
    if "sourceip" in spec[2].lower():
        selected = [r for r in selected if r.get("sourceip", r.get("source_ip")) == event.get("source_ip")]
    return aggregate(selected, groups, fields)


async def split_summary(client, plan, event, rows, shared_sources=(), *, strict=False):
    import asyncio
    try:
        async with asyncio.timeout(plan.get("timeout", 15)):
            result = await _split(client, plan, event, rows, shared_sources, strict)
            if sum(map(len, result.values())) > plan.get("max_rows",10000):
                raise QueryError("Summary 최대 결과 건수 초과")
            return result
    except TimeoutError as exc:
        raise QueryError("Summary 시간 초과") from exc


async def _split(client, plan, event, rows, shared_sources, strict):
    field = plan["user_id_field"]
    result = {checked_id(field_value(r, field)): [] for r in rows}
    if isinstance(client, MockQRadarClient):
        return {uid:local_summary(plan, event, rows, uid) for uid in result}
    for uid in (sorted(result) if "{{user_id}}" in plan["summary_aql"] else [None]):
        query, sources, *_ = render(plan, event, plan["sources"], "summary", uid)
        if set(sources).intersection(shared_sources):
            raise QueryError("여러 정책이 공유하는 로그소스의 집계 범위를 확인하세요.")
        try:
            page = await client.query_logs(event_id=str(event["id"]), aql=query, plan=plan, event=event,
                                           stage="summary", source_ids=sources, user_id=uid, fetch_all=True)
        except RemoteError as exc:
            raise QueryError("Summary 조회 실패") from exc
        if page.state != "complete":
            raise QueryError("Summary 결과 미완료")
        for item in page.rows:
            try:
                key = checked_id(field_value(item, field))
            except QueryError:
                key = None
            if (not isinstance(key, str) or key not in result or (uid and uid != key)
                    or (item.get("offense_id") is not None and numeric_id(item["offense_id"]) != event["id"])
                    or item.get("policy_id",plan["id"]) != plan["id"]
                    or item.get("service_id",plan.get("service_id")) != plan.get("service_id")):
                if strict:
                    raise QueryError("Summary 식별 또는 범위 불일치")
                continue
            if item.get("logsourceid") is not None and numeric_id(item["logsourceid"]) not in sources:
                if strict:
                    raise QueryError("Summary 시스템 또는 룰 범위 불일치")
                continue
            if item.get("rule_id") is not None and numeric_id(item["rule_id"]) not in plan.get("rules", []):
                if strict:
                    raise QueryError("Summary 시스템 또는 룰 범위 불일치")
                continue
            result[key].append(item)
    return result


def validate_fields(config,kind,rows):
    from datetime import datetime,timezone
    import math
    specs=config.get("aggregation",{}).get(kind+"_schema",[])
    for row in rows:
        for spec in specs:
            key=spec["key"]
            value=row.get(key)
            if value is None:
                if spec.get("required"):
                    raise QueryError(f"필수 {kind} 필드 누락 · {key}")
                continue
            fmt=spec.get("format")
            try:
                if fmt=="number" and (isinstance(value,bool) or not math.isfinite(float(value))):
                    raise ValueError
                if fmt=="text" and not isinstance(value,str):
                    raise ValueError
                if fmt=="kst":
                    if type(value) not in (int,float) or value<=0:
                        raise ValueError
                    datetime.fromtimestamp(value/1000,timezone.utc)
            except (ValueError,TypeError,OverflowError,OSError):
                raise QueryError(f"{kind} 필드 형식 오류 · {key}") from None
