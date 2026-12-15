from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class QueryResult:
    rows: tuple[dict[str, object], ...] = ()
    state: Literal["complete", "partial", "failed", "timeout"] = "complete"
    total: int | None = None


class QRadarClient(ABC):
    async def versions(self) -> QueryResult:
        raise NotImplementedError

    async def cancel_search(self, search_id: str):
        raise NotImplementedError

    async def cleanup_search(self, search_id: str):
        raise NotImplementedError

    async def list_sources(self, offset=0) -> QueryResult:
        raise NotImplementedError

    async def list_rules(self, offset=0) -> QueryResult:
        raise NotImplementedError

    async def get_event(self, key: int):
        return next((r for r in (await self.list_events()).rows if r["id"] == key), None)

    async def get_rule(self, key: int):
        return next((r for r in (await self.list_rules()).rows if r["id"] == key), None)

    async def start_search(self, event_id: int, aql: str, **scope) -> str:
        raise NotImplementedError

    async def search_status(self, search_id: str) -> str:
        raise NotImplementedError

    async def search_result(self, search_id: str, *, offset=0, limit=100) -> QueryResult:
        raise NotImplementedError

    @abstractmethod
    async def list_events(self, *, offset=0, limit=None) -> QueryResult:
        """탐지 이벤트 목록을 조회한다."""

    @abstractmethod
    async def query_logs(self, *, event_id: str, aql: str, **scope) -> QueryResult:
        """특정 이벤트의 정책별 원본 로그를 조회한다."""
