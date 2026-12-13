"""로컬 파일로 종료 신호를 받는 전용 단일 Uvicorn 프로세스."""
import os
import sys
import threading
from pathlib import Path

import uvicorn

from app import diagnostics as log
log.TRACE.set(os.environ["QRM_START_TRACE"])
try:
    from app.main import app
except Exception as error:
    log.event("backend","SERVER","ERROR",exc=error,state="FAIL",exit=1)
    raise SystemExit(1) from None

flag = Path(sys.argv[1])
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(os.environ["BACKEND_PORT"]),
                                       access_log=False, proxy_headers=False))


def observe():
    while not threading.Event().wait(0.4):
        if flag.exists():
            server.should_exit = True
            return


threading.Thread(target=observe, daemon=True).start()
server.run()
