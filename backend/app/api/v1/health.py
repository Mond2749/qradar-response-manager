from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

router = APIRouter(tags=["시스템"])


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health", summary="API 실행 상태")
async def health(response: Response) -> Health:
    """외부 서비스와 데이터베이스에 연결하지 않고 API 응답 여부만 확인한다."""
    response.headers["Cache-Control"] = "no-store"
    return Health()
