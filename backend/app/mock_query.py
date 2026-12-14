"""정책 편집기의 제한된 Mock SELECT 투영과 사용자별 COUNT 시연."""
import asyncio
from collections import Counter
import json
import re

from .aql import IDENTIFIER, WINDOW, QueryError, execute
from .models import Execution


def run_select(db, client, config, event, sources, rules, data, preview):
    summary = data.stage == "summary"
    query = " ".join(config["summary_aql" if summary else "aql"].split())
    group = None
    if summary:
        match = re.fullmatch(
            rf"SELECT ({IDENTIFIER}),\s*COUNT\(\*\) AS ({IDENTIFIER}) FROM events WHERE (.+) GROUP BY ({IDENTIFIER}) "
            + re.escape(WINDOW), query, re.I)
        if not match:
            raise QueryError("Summary는 사용자 ID, COUNT(*) AS 별칭과 GROUP BY 사용자 ID가 필요합니다.")
        group, alias = match[1].strip('"'), match[2].strip('"')
        if group != config["user_id_field"] or group != match[4].strip('"') or group == alias:
            raise QueryError("정책 사용자 ID와 그룹 기준, 별칭을 확인하세요.")
        # Validate and fetch the underlying scoped rows, then aggregate only those rows.
        config = {**config, "aql": f"SELECT * FROM events WHERE {match[3]} " + WINDOW}
    else:
        config = {**config, "aql": query}
    result = asyncio.run(execute(db, client, config, event, sources, rules, "logs",
                                 data.user_id, data.start, data.end, preview, True))
    if summary:
        before, window = result["query"].rsplit(" START ", 1)
        result["query"] = (f'SELECT {match[1]}, COUNT(*) AS {match[2]} ' + before.removeprefix("SELECT * ")
                           + f' GROUP BY {match[4]} START ' + window)
        if not preview:
            if any(not isinstance(r.get(group), str) or not r[group].strip() for r in result["rows"]):
                raise QueryError("집계 키 누락")
            counts = Counter(r[group] for r in result["rows"])
            result["rows"] = [{group: key, alias: count} for key, count in counts.items()]
            db.add(Execution(offense_id=event["id"], policy_id=config["id"], user_id=None,
                             stage="test-summary", query=result["query"], status=result["status"],
                             count=len(counts), elapsed_ms=result["elapsed_ms"]))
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
