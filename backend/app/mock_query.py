"""정책 편집기의 제한된 Mock SELECT 투영과 동적 집계 시연."""
import asyncio
from collections import defaultdict
import json
import re

from .aql import IDENTIFIER, WINDOW, QueryError, execute
from .models import Execution


def summary_spec(config, query):
    if not query.casefold().endswith(WINDOW.casefold()) and not re.search(r"\b(?:START|STOP|LAST|TIMES)\b", query, re.I):
        query += " " + WINDOW
    match = re.fullmatch(r"SELECT (.+?) FROM events WHERE (.+?) GROUP BY (.+?) " + re.escape(WINDOW), query, re.I)
    if not match:
        raise QueryError("Summary SELECT, WHERE, GROUP BY 및 기간을 확인하세요.")
    groups = [x.strip() for x in match[3].split(",")]
    if not all(re.fullmatch(IDENTIFIER, x) for x in groups) or config["user_id_field"] not in [x.strip('"') for x in groups]:
        raise QueryError("대상자 ID별 그룹이 필요합니다.")
    fields = {}
    for part in match[1].split(","):
        part = part.strip()
        if part in groups:
            key = part.strip('"')
            op, source = "", key
        else:
            m = re.fullmatch(rf"(COUNT|DISTINCTCOUNT|SUM|MIN|MAX|AVG)\(\s*({IDENTIFIER}|\*)\s*\) AS ({IDENTIFIER})", part, re.I)
            if not m or (m[2] == "*" and m[1].upper() != "COUNT"):
                raise QueryError("집계 필드와 별칭을 확인하세요.")
            op, source, key = m[1].upper(), m[2].strip('"'), m[3].strip('"')
            if key in [x.strip('"') for x in groups]:
                raise QueryError("그룹과 집계 별칭이 중복됩니다.")
        if key in fields or key == "Offense":
            raise QueryError("중복된 요약 필드입니다.")
        fields[key] = (op, source)
    if config["user_id_field"] not in fields:
        raise QueryError("대상자 ID를 반환해야 합니다.")
    return match, [x.strip('"') for x in groups], fields


def aggregate(rows, groups, fields):
    buckets = defaultdict(list)
    try:
        for row in rows:
            buckets[tuple(row[k] for k in groups)].append(row)
        output = []
        for batch in buckets.values():
            result = {}
            for key, (op, source) in fields.items():
                if not op:
                    result[key] = batch[0][source]
                    continue
                values = [r[source] for r in batch if r[source] is not None] if source != "*" else batch
                if op == "COUNT":
                    result[key] = len(values)
                elif op == "DISTINCTCOUNT":
                    result[key] = len(set(values))
                elif not values:
                    result[key] = None
                else:
                    result[key] = {"MIN":min, "MAX":max, "SUM":sum, "AVG":lambda v:sum(v)/len(v)}[op](values)
            output.append(result)
        return output
    except (TypeError, KeyError, ValueError) as exc:
        raise QueryError("집계 필드와 자료형을 확인하세요.") from exc


def projection(match, raw):
    before, window = raw.rsplit(" START ", 1)
    return f"SELECT {match[1]} " + before.removeprefix("SELECT * ") + f" GROUP BY {match[3]} START " + window


def run_select(db, client, config, event, sources, rules, data, preview):
    summary = data.stage == "summary"
    query = " ".join(config["summary_aql" if summary else "aql"].split())
    if summary:
        match, groups, fields = summary_spec(config, query)
        # Validate and fetch the underlying scoped rows, then aggregate only those rows.
        config = {**config, "query_mode":"offense", "aql": f"SELECT * FROM events WHERE {match[2]} " + WINDOW}
    else:
        config = {**config, "aql": query}
    result = asyncio.run(execute(db, client, config, event, sources, rules, "logs",
                                 data.user_id, data.start, data.end, preview, True))
    if summary:
        result["query"] = projection(match, result["query"])
        if not preview:
            result["rows"] = aggregate(result["rows"], groups, fields)
            db.add(Execution(offense_id=event["id"], policy_id=config["id"], user_id=None,
                             stage="test-summary", query=result["query"], status=result["status"],
                             count=len(result["rows"]), elapsed_ms=result["elapsed_ms"]))
    elif not preview:
        columns = re.split(r" FROM events WHERE ", query, maxsplit=1, flags=re.I)[0][7:]
        distinct = columns.upper().startswith("DISTINCT ")
        if distinct:
            columns = columns[9:]
        if columns != "*":
            fields = {}
            for column in columns.split(","):
                parts = re.split(" AS ", column.strip(), flags=re.I)
                key = parts[0].strip('"')
                if key.lower().startswith("utf8("):
                    key = "payload"
                fields[parts[-1].strip('"')] = key
            result["rows"] = [{alias: row.get(key) for alias, key in fields.items()} for row in result["rows"]]
        if distinct:
            result["rows"] = list({json.dumps(r, sort_keys=True): r for r in result["rows"]}.values())
    return result
