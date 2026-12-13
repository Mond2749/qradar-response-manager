import logging
from threading import Lock

from fastapi import FastAPI

from .api.v1 import router
from .core.config import Settings
from .core.errors import register_handlers
from .qradar import create_client
from .database import engine_for
from .qradar.options import Options


def create_app(settings: Settings) -> FastAPI:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(title="QRadar Response Manager", version="0.1.0")
    # 수집/소명/기존 Mock 테스트 경로에는 Real 클라이언트를 주입하지 않는다.
    app.state.qradar = create_client("mock", demo=True)
    app.state.connection = Options.from_env(settings)
    app.state.ariel_lock = Lock()
    app.state.engine = engine_for(settings)
    register_handlers(app)
    app.include_router(router)
    logging.getLogger("qrm.api").info("API 초기화 qradar=%s", settings.qradar_mode)
    return app


settings = Settings()
app = create_app(settings)
