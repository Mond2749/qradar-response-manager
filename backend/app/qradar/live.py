"""승인된 콘솔의 조회와 이 인스턴스가 만든 임시 검색만 처리한다."""
import asyncio
import json
import logging
import re
import ssl

import httpx

from .base import QRadarClient, QueryResult
from .options import Options

VERSIONS = "/api/help/versions"
OFFENSES = "/api/siem/offenses"
SOURCES = "/api/config/event_sources/log_source_management/log_sources"
RULES = "/api/analytics/rules"
SEARCHES = "/api/ariel/searches"
ERRORS = {401: "인증 실패", 403: "권한 부족", 404: "경로 또는 항목 없음", 429: "요청 한도 초과"}


class RemoteError(Exception):
    pass


class LiveQRadarClient(QRadarClient):
    def __init__(self, options: Options | None = None, *, transport=None):
        self.options = options
        self.transport = transport
        self.path = ""
        self.http_status = None
        self.owned = set()
        self.calls = []
        self.failure = None
        # 기본 HTTP 로그에는 AQL이 포함된 요청 URL이 기록될 수 있다.
        for logger in ("httpx", "httpcore"):
            logging.getLogger(logger).setLevel(logging.WARNING)

    async def _call(self, method, path, *, params=None, offset=0, limit=None, discover=False):
        cfg = self.options
        if cfg is None:
            raise NotImplementedError("연결 설정이 필요합니다.")
        self.path, self.http_status = path, None
        if not cfg.base_url or not cfg.token.get_secret_value():
            raise RemoteError("콘솔 주소와 SEC 토큰이 필요합니다.")
        if not discover and not cfg.version:
            raise RemoteError("지원 버전을 확인한 후 API Version을 지정하세요.")
        headers = {"SEC": cfg.token.get_secret_value(), "Accept": "application/json"}
        if not discover:
            headers["Version"] = cfg.version
        if limit is not None:
            headers["Range"] = f"items={offset}-{offset + limit - 1}"
        try:
            async with httpx.AsyncClient(verify=cfg.ssl_context(), timeout=cfg.connect_timeout,
                                         transport=self.transport, trust_env=False, follow_redirects=False) as session:
                async with session.stream(method, cfg.base_url + path, headers=headers, params=params) as response:
                    code = self.http_status = response.status_code
                    self.calls.append({"path": path, "status": code, "method": method})
                    if not 200 <= code < 300:
                        raise RemoteError(ERRORS.get(code, "QRadar 서버 오류" if code >= 500 else "HTTP 요청 거부"))
                    buf = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(buf) + len(chunk) > 2_000_000:
                            raise RemoteError("응답 크기 제한 초과")
                        buf.extend(chunk)
                    if not buf and method != "GET":
                        return {}
                    return json.loads(buf)
        except (httpx.TimeoutException, TimeoutError):
            raise RemoteError("시간 초과") from None
        except (ssl.SSLError, httpx.RequestError, OSError) as exc:
            cert = isinstance(exc, ssl.SSLError) or "CERTIFICATE" in str(exc).upper()
            raise RemoteError("SSL 인증서 오류" if cert else "연결 실패") from None
        except httpx.InvalidURL:
            raise RemoteError("콘솔 주소 또는 요청 길이를 확인하세요.") from None
        except (ValueError, RecursionError):
            raise RemoteError("응답 JSON 형식 오류") from None

    @staticmethod
    def _rows(data, limit):
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise RemoteError("목록 응답 형식 오류")
        if len(data) > limit:
            raise RemoteError("목록 제한 초과")
        return QueryResult(tuple(data))

    async def versions(self):
        return self._rows(await self._call("GET", VERSIONS, discover=True), 500)

    async def list_events(self):
        if self.options is None:
            raise NotImplementedError("연결 설정이 필요합니다.")
        n = min(5, self.options.max_rows)
        return self._rows(await self._call("GET", OFFENSES, limit=n, params={"sort": "-start_time"}), n)

    async def get_event(self, key):
        data = await self._call("GET", f"{OFFENSES}/{int(key)}")
        if not isinstance(data, dict) or data.get("id") != key:
            raise RemoteError("Offense ID 또는 상세 응답 형식 오류")
        return data

    async def catalog(self, path, offset):
        n = self.options.max_rows
        return self._rows(await self._call("GET", path, params={"fields": "id,name"},
                                           offset=offset, limit=n), n)

    async def list_sources(self, offset=0):
        return await self.catalog(SOURCES, offset)

    async def list_rules(self, offset=0):
        return await self.catalog(RULES, offset)

    async def start_search(self, event_id, aql, **scope):
        # 임의의 문자열을 그대로 외부로 전달하지 않는다.
        from ..aql import render
        if not scope.get("plan") or not scope.get("event") or event_id != scope["event"]["id"]:
            raise RemoteError("검증된 정책과 Offense가 필요합니다.")
        plan = scope["plan"]
        if not 0 < plan["minutes"] <= self.options.max_minutes:
            raise RemoteError("조회 기간 제한 초과")
        rendered, selected, _, _, _ = render(plan, scope["event"], scope["source_ids"], "logs", scope.get("user_id"))
        if rendered != aql or "--" in aql:
            raise RemoteError("허용되지 않은 조회입니다.")
        n = min(self.options.max_rows, plan["max_rows"])
        before, window = aql.rsplit(" START ", 1)
        allowed = ", ".join(map(str, selected))
        bounded = f"{before} AND logsourceid IN ({allowed}) LIMIT {n} START {window}"
        data = await self._call("POST", SEARCHES, params={"query_expression": bounded})
        key = data.get("search_id") if isinstance(data, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", key):
            raise RemoteError("검색 ID 응답 오류")
        self.owned.add(key)
        return key

    def _search(self, key):
        if key not in self.owned:
            raise RemoteError("현재 테스트가 생성한 검색이 아닙니다.")
        return SEARCHES + "/" + key

    async def search_status(self, search_id):
        data = await self._call("GET", self._search(search_id))
        return data.get("status") if isinstance(data, dict) else "ERROR"

    async def search_result(self, search_id, *, offset=0, limit=100):
        limit = min(self.options.max_rows, limit)
        result = await self._call("GET", self._search(search_id) + "/results", offset=offset, limit=limit)
        return self._rows(result.get("events") if isinstance(result, dict) else None, limit)

    async def cancel_search(self, search_id):
        await self._call("POST", self._search(search_id), params={"status": "CANCELED"})

    async def cleanup_search(self, search_id):
        await self._call("DELETE", self._search(search_id))
        self.owned.remove(search_id)

    async def query_logs(self, *, event_id, aql, **scope):
        key = None
        done = False
        try:
            async with asyncio.timeout(min(self.options.search_timeout, scope["plan"]["timeout"])):
                key = await self.start_search(int(event_id), aql, **scope)
                while True:
                    state = await self.search_status(key)
                    if state == "COMPLETED":
                        done = True
                        return await self.search_result(key, limit=scope["plan"]["max_rows"])
                    if state not in {"WAIT", "EXECUTE", "SORTING", "WAITING", "RUNNING"}:
                        raise RemoteError("Ariel 검색 실패")
                    await asyncio.sleep(0.5)
        except TimeoutError:
            raise RemoteError("검색 시간 초과") from None
        finally:
            if key:
                self.failure = (self.path, self.http_status) if not done or self.http_status not in (200, 206) else None
                cleanup_error = None
                if not done:
                    try:
                        await self.cancel_search(key)
                    except RemoteError as exc:
                        cleanup_error = (self.path, self.http_status, str(exc))
                try:
                    await self.cleanup_search(key)
                except RemoteError as exc:
                    cleanup_error = (self.path, self.http_status, str(exc))
                if cleanup_error:
                    self.failure = cleanup_error[:2]
                    raise RemoteError(f"임시 검색 취소 또는 정리 실패 · {cleanup_error[2]}")
