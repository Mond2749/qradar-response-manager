import uvicorn

from .main import app, settings

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=settings.backend_port,
        log_level="warning" if settings.log_level=="WARN" else settings.log_level.lower(),
        access_log=False,
    )
