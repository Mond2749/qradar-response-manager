import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger("qrm.api")


def register_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        messages = {404: "요청한 경로를 찾을 수 없습니다.", 405: "허용되지 않은 요청 방식입니다."}
        return JSONResponse(
            {"detail": messages.get(exc.status_code, exc.detail if exc.status_code < 500 else "조회에 실패했습니다.")},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "입력값을 확인하세요."}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("처리 오류 method=%s type=%s", request.method, type(exc).__name__)
        return JSONResponse({"detail": "서버 내부 오류가 발생했습니다."}, status_code=500)
