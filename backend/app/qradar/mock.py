from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .base import QRadarClient, QueryResult

# 동일 프로세스의 진단 미리보기와 승인에서 같은 가상 Offense 시각을 사용한다.
DEMO_START = datetime.now(timezone.utc).replace(microsecond=0)

RULES = {
    3101: "CandyTops 문서 내보내기",
    3102: "기타 파일 접근",
    3103: "CandyMobile 공통 반출",
    3104: "CandyMobile 조회 실패",
    3105: "CandyMobile 이벤트 없음",
}


SOURCES = {
    1: ("캔디탑스 고객조회", "고객조회"), 2: ("캔디탑스 고객 다운로드", "다운로드"),
    3: ("캔디모바일 고객조회", "고객조회"), 4: ("캔디모바일 고객 다운로드", "다운로드"),
    5: ("캔디탑스 관리자 접속", "관리자 접속"), 99: ("가상 미분류 소스", "미분류"),
}
EXTRA = {
    4101: "캔디탑스 고객정보 과다 조회", 4102: "캔디탑스 업무시간 외 고객정보 조회",
    4103: "캔디탑스 고객정보 대량 다운로드", 4104: "캔디모바일 고객정보 과다 조회",
    4105: "캔디모바일 고객정보 대량 다운로드", 4106: "캔디탑스 관리자 접속",
    4190: "가상 미등록 사용자 정의", 4191: "가상 기본 Notification", 4192: "가상 기본 Offense",
}
# 가상 원천에서만 제공하는 룰과 소스의 연결 근거다.
SCENARIOS = {
    7001: [(3101, 1)], 7002: [(3102, 1)], 7003: [(3103, 1)], 7004: [(3104, 3)], 7005: [(3105, 3)],
    8001: [(4101, 1)], 8002: [(4102, 1)], 8003: [(4103, 2)], 8004: [(4104, 3)],
    8005: [(4105, 4)], 8006: [(4101, 1), (4102, 1)], 8007: [(4101, 1), (4106, 5)],
    8008: [(4101, 99)], 8009: [(4101, 3)], 8010: [(4103, 2)], 8011: [(4104, 3)],
    8012: [(4190, 1)], 8013: [(4191, 1)], 8014: [(4192, 3)],
    8015: [(4192, 3), (4101, 1)], 8016: [(4191, 1), (4190, 1)],
}


def demo_row(actor: str, index=1):
    uid = f"demo-{actor.lower()}"
    name = f"가상대상 {actor}"
    return {
        "marker": f"{actor}-{index:02}", "action": "가상 문서 조회",
        "user_id": uid, "user_name": name, "account": uid, "display": name,
    }


class MockQRadarClient(QRadarClient):
    """합성 응답 전용. 검색 상태는 프로세스 안에 최근 256건만 유지한다."""

    def __init__(self, demo=False, scenario=None):
        self.scenario = scenario
        self.demo = demo
        self.now = DEMO_START
        self.searches = OrderedDict()

    async def versions(self):
        return QueryResult(({"version": "Mock"},))

    async def cancel_search(self, search_id):
        event_id, _, scope = self.searches[search_id]
        self.searches[search_id] = (event_id, "CANCELED", scope)

    async def cleanup_search(self, search_id):
        self.searches.pop(search_id, None)

    async def list_events(self, *, offset=0, limit=None):
        if self.scenario:
            return QueryResult((self.scenario,)[offset:offset + limit if limit is not None else None])
        if not self.demo:
            return QueryResult()
        events = []
        for i, (key, pairs) in enumerate(SCENARIOS.items()):
            moment = self.now - timedelta(minutes=i * 5)
            names = RULES | EXTRA
            rules = [{"id": rid, "name": names[rid], "source_id": sid,
                      "mock_default": rid in (4191, 4192)} for rid, sid in pairs]
            events.append({
                "id": key, "rule_id": pairs[0][0] if len(pairs) == 1 else None,
                "description": " / ".join(r["name"] for r in rules), "rules": rules,
                "log_sources": [{"id": sid} for sid in dict.fromkeys(s for _, s in pairs)],
                "offense_source": "demo-a", "offense_type": "mock_user",
                "start_time": moment.isoformat(), "last_updated_time": moment.isoformat(),
                "source_ip": "192.0.2.10", "status": "OPEN", "event_count": len(pairs),
                "first_persisted_time": (moment + timedelta(seconds=1)).isoformat(),
                "last_persisted_time": (moment + timedelta(seconds=2)).isoformat(), "close_time": None,
                "flow_count": 0, "source_count": len(pairs), "username_count": 1,
                "magnitude": 4, "severity": 3, "credibility": 5, "relevance": 4,
                "categories": ["합성 탐지"], "domain_id": 0,
            })
        return QueryResult(tuple(events[offset:offset + limit if limit is not None else None]))

    async def list_rules(self, offset=0):
        return QueryResult(tuple({"id": k, "name": v} for k, v in (RULES | EXTRA).items())[offset:] if self.demo else ())

    async def list_sources(self, offset=0):
        return QueryResult(tuple({"id": k, "name": v[0], "action": v[1]} for k, v in SOURCES.items())[offset:])

    async def start_search(self, event_id, aql, **scope):
        if not await self.get_event(event_id):
            raise KeyError(event_id)
        key = uuid4().hex
        self.searches[key] = (event_id, "WAITING", scope)
        if len(self.searches) > 256:
            self.searches.popitem(last=False)
        return key

    async def search_status(self, search_id):
        event_id, state, scope = self.searches[search_id]
        if state == "CANCELED":
            return state
        if state == "WAITING":
            state = "RUNNING"
        else:
            state = {7004: "ERROR", 8010: "TIMEOUT"}.get(event_id, "COMPLETED")
        self.searches[search_id] = (event_id, state, scope)
        return state

    async def search_result(self, search_id, *, offset=0, limit=100):
        event_id, state, scope = self.searches[search_id]
        if state in {"ERROR", "TIMEOUT", "CANCELED"}:
            return QueryResult(state="failed")
        if state != "COMPLETED":
            return QueryResult(state="partial")
        if self.scenario:
            selected = self.scenario["rules"][0]
            rows = [{**demo_row("A", i), "rule_id": selected["id"], "logsourceid": selected["source_id"],
                     "offense_id": event_id, "action": self.scenario["action"]} for i in (1, 2)]
            return QueryResult(tuple(rows[offset:offset + limit]))
        if event_id == 7005:
            return QueryResult()
        if "start" in scope:
            instant = datetime.fromisoformat(scope["anchor"])
            if not scope["start"] <= instant <= scope["end"]:
                return QueryResult()
        actors = [("A", 1), ("B", 1), ("A", 2), ("C", 1), ("D", 1)] if event_id == 7001 else [
            ("B" if event_id < 8000 else "A", 1)
        ]
        rows = []
        for rid, sid in SCENARIOS[event_id]:
            if rid not in scope.get("rule_ids", [rid]) or sid not in scope.get("source_ids", [sid]):
                continue
            for actor, index in actors:
                row = {**demo_row(actor, index), "rule_id": rid, "logsourceid": sid,
                       "offense_id": event_id, "action": SOURCES[sid][1]}
                if not scope.get("user_id") or scope["user_id"] == row["user_id"]:
                    rows.append(row)
        if event_id == 8011 and scope.get("user_id"):
            rows.append({**rows[0], **demo_row("B")} if rows else demo_row("B"))
        return QueryResult(tuple(rows[offset:offset + limit]))

    async def query_logs(self, *, event_id, aql, **scope):
        if not self.demo:
            return QueryResult()
        from .. import diagnostics as log
        key = await self.start_search(int(event_id), aql, **scope)
        self.last_key = key
        try:
            while (state := await self.search_status(key)) == "RUNNING":
                pass
            if state == "TIMEOUT":
                await self.cancel_search(key)
                log.event("aql","CANCEL",state="OK",ariel_id=log.search_id(key))
                return QueryResult(state="timeout")
            return await self.search_result(key)
        finally:
            await self.cleanup_search(key)
            log.event("aql","CLEANUP",state="OK",ariel_id=log.search_id(key))
