from .base import QRadarClient
from .mock import MockQRadarClient


def create_client(mode: str, *, demo: bool = False, connection=None, transport=None) -> QRadarClient:
    if mode == "mock":
        return MockQRadarClient(demo=demo)
    if mode == "real" and connection is not None:
        from .live import LiveQRadarClient
        return LiveQRadarClient(connection, transport=transport)
    raise ValueError("QRadar 모드 또는 연결 설정 오류")
