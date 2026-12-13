from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ...database import DB
from ...classification import classify, normalize
from ...aql import EVENTS, QueryError, render

router = APIRouter(prefix="/mock", tags=["Mock 전용 · 비공식 시연 응답"])


@router.get("/siem/offenses")
async def offenses(request: Request, simulate_error: bool = False):
    if simulate_error:
        raise HTTPException(503)
    return (await request.app.state.qradar.list_events()).rows


@router.get("/siem/offenses/{key}")
async def offense(key: int, request: Request):
    result = await request.app.state.qradar.get_event(key)
    if not result:
        raise HTTPException(404)
    return result


@router.get("/log_sources")
async def sources(request: Request):
    return (await request.app.state.qradar.list_sources()).rows


@router.get("/analytics/rules")
async def rules(request: Request):
    return (await request.app.state.qradar.list_rules()).rows


@router.get("/analytics/rules/{key}")
async def rule(key: int, request: Request):
    result = await request.app.state.qradar.get_rule(key)
    if not result:
        raise HTTPException(404)
    return result


class Search(BaseModel):
    offense_id: int
    aql: str = ""


@router.post("/ariel/searches", status_code=202)
async def start(data: Search, request: Request, db: DB):
    client = request.app.state.qradar
    raw = await client.get_event(data.offense_id)
    if not raw:
        raise HTTPException(404)
    event = normalize(raw)
    allowed = classify(db, event).allowed
    if not allowed:
        raise HTTPException(409, "제외된 탐지입니다.")
    try:
        query, sources, _, start_at, end_at = render(
            {"aql": data.aql or EVENTS, "user_id_field": "user_id", "query_mode": "offense", "minutes": 60},
            event, sorted({r["source_id"] for r in allowed}), "logs",
        )
        key = await client.start_search(data.offense_id, query, source_ids=sources, start=start_at, end=end_at,
                                        anchor=event["start_time"], rule_ids=[r["id"] for r in allowed])
    except QueryError as exc:
        raise HTTPException(422, str(exc))
    except KeyError:
        raise HTTPException(404)
    return {"search_id": key, "status": "WAITING"}


@router.get("/ariel/searches/{key}")
async def status(key: str, request: Request):
    try:
        return {"search_id": key, "status": await request.app.state.qradar.search_status(key)}
    except KeyError:
        raise HTTPException(404)


@router.get("/ariel/searches/{key}/results")
async def results(key: str, request: Request, offset: int = 0, limit: int = 100):
    if offset < 0 or not 1 <= limit <= 1000:
        raise HTTPException(422)
    try:
        result = await request.app.state.qradar.search_result(key, offset=offset, limit=limit)
    except KeyError:
        raise HTTPException(404)
    if result.state == "failed":
        raise HTTPException(502)
    if result.state == "partial":
        raise HTTPException(409, "검색이 완료되지 않았습니다.")
    return {"events": result.rows}
