import logging
import os
from pathlib import Path
from threading import Lock

from fastapi import FastAPI

from .api.v1 import router, diagnostic, hr
from . import __version__, diagnostics, access
from .core.config import Settings
from .core.errors import register_handlers
from .qradar import create_client
from .database import engine_for
from .qradar.options import Options
from .vdi import serve_bundle


def create_app(settings: Settings) -> FastAPI:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    web = os.getenv("QRM_STATIC_DIR")
    app = FastAPI(title="QRadar Response Manager", version=__version__,
                  docs_url=None if web else "/docs", redoc_url=None if web else "/redoc")
    app.middleware("http")(access.protect)
    app.middleware("http")(diagnostic.trace)
    app.include_router(access.router)
    app.state.last_checks = {}
    try:
        diagnostics.initialize()
    except OSError:
        logging.getLogger("qrm.api").warning("로그 폴더 쓰기 권한 확인 필요")
    app.state.settings = settings
    app.state.empty_profile = os.getenv("QRM_PROFILE") == "empty"
    app.state.environment = "mock" if not app.state.empty_profile else os.getenv("QRM_ENVIRONMENT","validation")
    if app.state.empty_profile and app.state.environment not in ("validation","production"):
        raise RuntimeError("빈 DB 프로필은 검증 또는 운영 환경을 지정하세요.")
    if app.state.environment=="mock":
        if settings.qradar_mode!="mock":
            raise RuntimeError("Mock 프로필에서는 실제 QRadar 연결을 사용할 수 없습니다.")
        settings.qrm_hr_jdbc_enabled = False
    app.state.hr_connection = hr.ConnectionSettings()
    app.state.hr_driver_root = hr.driver_root(settings)
    # 수집/소명/기존 Mock 테스트 경로에는 Real 클라이언트를 주입하지 않는다.
    app.state.qradar = create_client("mock", demo=True)
    try:
        app.state.connection = Options.from_env(settings)
        if app.state.connection.ca_pem:
            app.state.connection.ssl_context()
    except (ValueError, OSError) as exc:
        # 설정 오류 시 기존 모드를 유지하고 관리자 재설정 전까지 외부 연결을 차단한다.
        app.state.connection = Options(mode=settings.qradar_mode)
        app.state.last_checks["API 인증"] = "연동 설정 또는 CA 파일 확인 필요"
        diagnostics.event("qradar_api", "CONFIG", "ERROR", exc=exc)
    app.state.ariel_lock = Lock()
    app.state.aql_preview_lock = Lock()
    app.state.aql_previews = {}
    app.state.rc2_previews = {}
    app.state.collection_lock = Lock()
    app.state.engine = engine_for(settings)
    register_handlers(app)
    app.include_router(router)
    from .api.v1.operations import install
    install(app)
    if web:
        serve_bundle(app, Path(web), Path(os.environ["QRM_SWAGGER_DIR"]))
    logging.getLogger("qrm.api").info("API 초기화 qradar=%s", settings.qradar_mode)
    return app


settings = Settings()
app = create_app(settings)
