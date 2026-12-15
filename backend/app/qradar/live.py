"""승인된 콘솔의 조회와 이 인스턴스가 만든 임시 검색만 처리한다."""
import asyncio
import json
import logging
import re
import ssl
from time import monotonic

from .. import diagnostics as log

import httpx

from .base import QRadarClient, QueryResult
from .options import Options

VERSIONS = "/api/help/versions"
OFFENSES = "/api/siem/offenses"
SOURCES = "/api/config/event_sources/log_source_management/log_sources"
RULES = "/api/analytics/rules"
SEARCHES = "/api/ariel/searches"
PENDING = ("WAIT", "EXECUTE", "SORTING", "WAITING", "RUNNING")
ERRORS = {401: "인증 실패", 403: "권한 부족", 404: "경로 또는 항목 없음", 429: "요청 한도 초과", 406: "API 버전 또는 응답 형식 불일치",
          422: "요청 형식 또는 AQL 검색 실패"}


class RemoteError(Exception):
    pass


def validate_page(header, status, offset, limit, count, expected=None, *, ariel=False):
    """Validate inclusive zero-based ranges. Never accept conflicting counts."""
    if type(count) is not int or count < 0 or count > limit:
        raise RemoteError("응답 페이지 건수 제한 초과")
    if header:
        if len(header) > 128:
            raise RemoteError("부분 응답 범위 헤더 형식 오류")
        # Standard QRadar format; accept harmless spacing and '=' variants.
        match = re.fullmatch(r"items(?:\s*=\s*|\s+)(\d{1,10})\s*-\s*(\d{1,10})\s*/\s*(\d{1,10}|\*)", header.strip(), re.I)
        empty = re.fullmatch(r"items(?:\s*=\s*|\s+)\*\s*/\s*(\d{1,10})", header.strip(), re.I)
        if empty and count == 0:
            total = int(empty[1])
            if offset < total or (expected is not None and total != expected):
                raise RemoteError("빈 응답 범위와 전체 건수 불일치")
            return total
        if not match:
            raise RemoteError("부분 응답 범위 헤더 형식 오류")
        first, last = int(match[1]), int(match[2])
        total = int(match[3]) if match[3] != "*" else expected
        if first != offset or last != offset + count - 1 or count == 0:
            raise RemoteError("부분 응답 범위와 실제 행 수 불일치")
        if total is not None and (last >= total or (expected is not None and total != expected)):
            raise RemoteError("부분 응답 전체 건수 불일치")
        if count < limit and (total is None or offset + count != total):
            raise RemoteError("응답 페이지 미완료")
        return total
    # Some Ariel versions/proxies omit Content-Range. Only an entire first page
    # independently verified by COMPLETED record_count can be accepted.
    if ariel and expected is not None and offset == 0 and count == expected:
        return expected
    if status == 206 or ariel:
        error = RemoteError("부분 응답 범위를 검증할 수 없습니다 · Content-Range 또는 record_count 확인")
        error.code = "RANGE_MISSING"
        raise error
    # Legacy 200 list retrieval remains compatible. Catalog full sync separately
    # requires a verified total.
    return None


class LiveQRadarClient(QRadarClient):
    def __init__(self, options: Options | None = None, *, transport=None):
        self.options = options
        self.transport = transport
        self.path = ""
        self.http_status = None
        self.owned = set()
        self.expected_counts = {}
        self.search_limits = {}
        self.full_results = {}
        self.page_total = None
        self.calls = []
        self.failure = None
        # 기본 HTTP 로그에는 AQL이 포함된 요청 URL이 기록될 수 있다.
        for logger in ("httpx", "httpcore"):
            logging.getLogger(logger).setLevel(logging.WARNING)

    async def _call(self, method, path, **kwargs):
        start = monotonic()
        endpoint = re.sub(r"^(/api/(?:siem/offenses|ariel/searches))/[^/]+",r"\1/{id}",path)
        fields = dict(method=method,endpoint=endpoint,mode="real",
                      version=self.options.version if self.options else "")
        log.event("qradar_api","BEGIN",**fields)
        code, count = "REQUEST", 0
        try:
            # 기존 검색의 상태·결과 GET만 재시도한다. 생성 POST는 반복하지 않는다.
            for attempt in range(3):
                try:
                    result = await self._request(method,path,**kwargs)
                    break
                except RemoteError:
                    if (attempt==2 or method!="GET" or not path.startswith(SEARCHES+"/")
                            or self.http_status not in (429,500,502,503,504)):
                        raise
                    await asyncio.sleep(0.25 * 2**attempt)
            rows = result.get("events",result) if isinstance(result,dict) else result
            count = len(rows) if isinstance(rows,list) else int(bool(rows))
            code = "OK"
            return result
        except asyncio.CancelledError:
            code = "TIMEOUT"
            raise
        except RemoteError as exc:
            code = {401:"AUTH",403:"DENIED",404:"NOT_FOUND",406:"VERSION",429:"THROTTLE"}.get(
                self.http_status,"REMOTE" if (self.http_status or 0)>=500 else "REQUEST")
            if "버전" in str(exc):
                code = "VERSION"
            elif "JSON" in str(exc):
                code = "JSON"
            elif "시간 초과" in str(exc):
                code = "TIMEOUT"
            code = getattr(exc,"code",code)
            if code == "RANGE_MISSING":
                code = "RANGE"
            raise
        finally:
            log.event("qradar_api",code,"INFO" if code=="OK" else "ERROR",status=self.http_status,
                      elapsed_ms=round((monotonic()-start)*1000),count=count,**fields)

    async def _request(self, method, path, *, params=None, offset=0, limit=None, discover=False):
        cfg = self.options
        if cfg is None:
            raise RemoteError("연결 설정이 필요합니다.")
        self.path, self.http_status = path, None
        self.page_total = None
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
                        if code == 416 and limit is not None and method == "GET" and path in (OFFENSES, SOURCES, RULES):
                            header = response.headers.get("Content-Range", "")
                            if re.fullmatch(r"items(?:\s*=\s*|\s+)\*\s*/\s*0", header.strip(), re.I) and offset == 0:
                                self.page_total = 0
                                return []
                        if code in (400, 409, 422):
                            async for block in response.aiter_bytes(2048):
                                if b"version" in block.lower():
                                    raise RemoteError("API 버전 불일치")
                                break
                        raise RemoteError(ERRORS.get(code, "QRadar 서버 오류" if code >= 500 else "HTTP 요청 거부"))
                    buf = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(buf) + len(chunk) > 2_000_000:
                            raise RemoteError("응답 크기 제한 초과")
                        buf.extend(chunk)
                    if not buf and method != "GET":
                        return {}
                    data = json.loads(buf)
                    if limit is not None:
                        rows = data.get("events") if isinstance(data, dict) else data
                        if not isinstance(rows, list):
                            raise RemoteError("목록 응답 형식 오류")
                        header = response.headers.get("Content-Range", "")
                        ariel = path.startswith(SEARCHES + "/") and path.endswith("/results")
                        key = path.split("/")[-2] if ariel else None
                        expected = self.expected_counts.get(key)
                        details = dict(endpoint=(SEARCHES + "/{id}/results") if ariel else path,
                                       status=code, range_offset=offset, range_limit=limit,
                                       count=len(rows), header_present=bool(header), expected_count=expected)
                        # Only numerical range metadata is recorded; never arbitrary server header text.
                        m = re.fullmatch(r"items(?:\s*=\s*|\s+)(\d{1,10})\s*-\s*(\d{1,10})\s*/\s*(\d{1,10}|\*)", header.strip(), re.I)
                        if m:
                            details.update(range_start=int(m[1]), range_end=int(m[2]),
                                           range_total=int(m[3]) if m[3] != "*" else None)
                        try:
                            self.page_total = validate_page(header, code, offset, limit, len(rows), expected, ariel=ariel)
                        except RemoteError:
                            log.event("qradar_api", "RANGE", "ERROR", **details)
                            self.calls[-1].update({k: v for k, v in details.items() if k not in ("endpoint", "status")})
                            raise
                        log.event("qradar_api", "RANGE", **details)
                        self.calls[-1].update({k: v for k, v in details.items() if k not in ("endpoint", "status")})
                    elif path.startswith(SEARCHES + "/") and path.endswith("/results"):
                        # Explicit full-response fallback, only for a verified count.
                        key = path.split("/")[-2]
                        rows = data.get("events") if isinstance(data,dict) else None
                        expected = self.expected_counts.get(key)
                        if code != 200 or not isinstance(rows,list) or expected is None or len(rows) != expected:
                            raise RemoteError("전체 응답 건수 검증 실패")
                        if response.headers.get("Content-Range"):
                            validate_page(response.headers["Content-Range"], code, 0, max(1,expected), len(rows), expected, ariel=True)
                    return data
        except httpx.ConnectTimeout:
            error = RemoteError("연결 시간 초과")
            error.code = "CONNECT_TIMEOUT"
            raise error from None
        except (httpx.TimeoutException, TimeoutError):
            raise RemoteError("시간 초과") from None
        except (ssl.SSLError, httpx.RequestError, OSError) as exc:
            code = log.network_code(exc)
            error = RemoteError(log.MESSAGES[code])
            error.code = code
            raise error from None
        except httpx.InvalidURL:
            raise RemoteError("콘솔 주소 또는 요청 길이를 확인하세요.") from None
        except (ValueError, RecursionError):
            raise RemoteError("응답 JSON 형식 오류") from None

    def _rows(self, data, limit):
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise RemoteError("목록 응답 형식 오류")
        if len(data) > limit:
            raise RemoteError("목록 제한 초과")
        return QueryResult(tuple(data), total=self.page_total)

    async def versions(self):
        return self._rows(await self._call("GET", VERSIONS, discover=True), 500)

    async def list_events(self, *, offset=0, limit=None, period=None):
        if self.options is None:
            raise RemoteError("연결 설정이 필요합니다.")
        n = min(5 if limit is None else limit, self.options.max_rows)
        params = {"sort": "-start_time"}
        if period is not None:
            params["filter"] = f"start_time >= {int(period[0])} and start_time <= {int(period[1])}"
        return self._rows(await self._call("GET", OFFENSES, offset=offset, limit=n, params=params), n)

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
        from ..aql import bounded_query, render
        if not scope.get("plan") or not scope.get("event") or event_id != scope["event"]["id"]:
            raise RemoteError("검증된 정책과 Offense가 필요합니다.")
        plan = scope["plan"]
        if not 0 < plan["minutes"] <= self.options.max_minutes:
            raise RemoteError("조회 기간 제한 초과")
        rendered, selected, _, _, _ = render(
            plan, scope["event"], scope["source_ids"], scope.get("stage", "logs"), scope.get("user_id"),
            scope.get("start"), scope.get("end"),
        )
        if rendered != aql or "--" in aql:
            raise RemoteError("허용되지 않은 조회입니다.")
        n = plan["max_rows"] if scope.get("fetch_all") is True else min(self.options.max_rows, plan["max_rows"])
        if not 0 < n <= 10000:
            raise RemoteError("정책 최대 조회 건수 확인 필요")
        bounded = bounded_query(aql, selected, n + 1)
        data = await self._call("POST", SEARCHES, params={"query_expression": bounded})
        key = data.get("search_id") if isinstance(data, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", key):
            raise RemoteError("검색 ID 응답 오류")
        self.owned.add(key)
        self.search_limits[key] = n
        self.last_key = key
        log.event("aql","SEARCH",ariel_id=log.search_id(key),state="BEGIN",masked=True)
        return key

    def _search(self, key):
        if key not in self.owned:
            raise RemoteError("현재 테스트가 생성한 검색이 아닙니다.")
        return SEARCHES + "/" + key

    async def search_status(self, search_id):
        data = await self._call("GET", self._search(search_id))
        if isinstance(data, dict) and data.get("status") == "COMPLETED" and "record_count" in data:
            count = data["record_count"]
            if type(count) is not int or count < 0:
                raise RemoteError("Ariel 결과 건수 형식 오류")
            self.expected_counts[search_id] = count
        return data.get("status") if isinstance(data, dict) else "ERROR"

    async def search_result(self, search_id, *, offset=0, limit=100):
        limit = min(self.options.max_rows, limit)
        count = self.expected_counts.get(search_id)
        if count is not None and offset >= count:
            return QueryResult(total=count)
        if search_id in self.full_results:
            return QueryResult(self.full_results[search_id][offset:offset+limit], total=count)
        try:
            result = await self._call("GET", self._search(search_id) + "/results", offset=offset, limit=limit)
        except RemoteError as exc:
            if (getattr(exc,"code",None) != "RANGE_MISSING" or offset != 0 or count is None
                    or count > self.search_limits.get(search_id,0)):
                raise
            # No ranged metadata: re-fetch the entire bounded search without
            # Range. Accept only a 200 and exact COMPLETED record_count (2MB cap).
            result = await self._call("GET", self._search(search_id) + "/results")
            rows = self._rows(result.get("events") if isinstance(result,dict) else None, count).rows
            if len(rows) != count:
                raise RemoteError("전체 응답 불일치")
            self.full_results[search_id] = rows
            return QueryResult(rows[:limit], total=count)
        page = self._rows(result.get("events") if isinstance(result, dict) else None, limit)
        total = count if count is not None else page.total
        if total is None or len(page.rows) != min(limit, max(total - offset, 0)):
            raise RemoteError("Ariel 결과 건수 불일치 · 전체/부분 응답 확인")
        self.expected_counts[search_id] = total
        return QueryResult(page.rows, total=total)

    async def cancel_search(self, search_id):
        await self._call("POST", self._search(search_id), params={"status": "CANCELED"})

    async def cleanup_search(self, search_id):
        await self._call("DELETE", self._search(search_id))
        self.owned.remove(search_id)
        self.expected_counts.pop(search_id, None)
        self.search_limits.pop(search_id, None)
        self.full_results.pop(search_id, None)

    async def query_logs(self, *, event_id, aql, **scope):
        key = None
        done = False
        try:
            async with asyncio.timeout(min(self.options.search_timeout, scope["plan"]["timeout"])):
                key = await self.start_search(int(event_id), aql, **scope)
                while True:
                    state = await self.search_status(key)
                    log.event("aql","SEARCH",state=state,ariel_id=log.search_id(key))
                    if state == "COMPLETED":
                        done = True
                        page_size = self.options.max_rows
                        limit = scope["plan"]["max_rows"] if scope.get("fetch_all") is True else min(scope["plan"]["max_rows"], page_size)
                        count = self.expected_counts.get(key)
                        sample = scope.get("diagnostic_sample") is True
                        if count is not None and count > limit and not sample:
                            raise RemoteError("조회 상한 초과 · 전체 결과를 확인할 수 없습니다.")
                        rows = []
                        while True:
                            page = await self.search_result(key, offset=len(rows), limit=min(page_size, limit-len(rows)))
                            rows.extend(page.rows)
                            if page.total is None:
                                raise RemoteError("Ariel 전체 건수 확인 불가")
                            if page.total > limit:
                                if sample:
                                    return QueryResult(tuple(rows), state="partial", total=page.total)
                                raise RemoteError("조회 상한 초과 · 일부 결과만 반환되었습니다.")
                            if len(rows) == page.total:
                                return QueryResult(tuple(rows), total=page.total)
                            if not page.rows or len(rows) >= limit:
                                raise RemoteError("Ariel 페이지 미완료")
                    if state == "TIMEOUT":
                        raise RemoteError("검색 시간 초과")
                    if state not in PENDING:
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
                        log.event("aql","CANCEL",state="OK",ariel_id=log.search_id(key))
                    except RemoteError as exc:
                        log.event("aql","CANCEL","ERROR",state="FAIL",ariel_id=log.search_id(key))
                        cleanup_error = (self.path, self.http_status, str(exc))
                try:
                    await self.cleanup_search(key)
                    log.event("aql","CLEANUP",state="OK",ariel_id=log.search_id(key))
                except RemoteError as exc:
                    log.event("aql","CLEANUP","ERROR",state="FAIL",ariel_id=log.search_id(key))
                    cleanup_error = (self.path, self.http_status, str(exc))
                if cleanup_error:
                    self.failure = cleanup_error[:2]
                    raise RemoteError(f"임시 검색 취소 또는 정리 실패 · {cleanup_error[2]}")
