"""오프라인 웹 자산과 사용자가 요청한 경우에만 실행하는 연결 점검."""
import ctypes
import os
import platform
import shutil
import socket
import ssl
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .qradar.options import Options
from . import diagnostics as log


def serve_bundle(app: FastAPI, web: Path, swagger: Path):
    if os.name == "nt":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")
    app.mount("/swagger", StaticFiles(directory=swagger), name="swagger")

    @app.get("/docs", include_in_schema=False)
    def local_docs():
        return get_swagger_ui_html(
            openapi_url="/openapi.json", title="QRadar Response Manager · API",
            swagger_js_url="/swagger/swagger-ui-bundle.js", swagger_css_url="/swagger/swagger-ui.css",
            swagger_favicon_url="/mark.svg", swagger_ui_parameters={"validatorUrl": None},
        )

    @app.get("/mark.svg", include_in_schema=False)
    def logo():
        return FileResponse(web / "mark.svg")

    @app.get("/{page:path}", include_in_schema=False)
    def spa(page: str):
        if page.split("/")[0] in ("api", "docs", "swagger", "assets") or "." in page:
            raise HTTPException(404)
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})


def check_https(address: str, options: Options):
    try:
        origin = Options(base_url=address if "://" in address else "https://" + address).base_url
        target = urlsplit(origin)
        if not target.hostname or target.port not in (443, None):
            raise ValueError
    except ValueError:
        return {"TCP 443": "HTTPS 호스트 이름 또는 주소를 확인하세요."}
    result = {}
    try:
        with socket.create_connection((target.hostname, 443), timeout=options.connect_timeout) as channel:
            result["TCP 443"] = "연결 성공"
            context = options.model_copy(update={"verify_ssl": True}).ssl_context()
            with context.wrap_socket(channel, server_hostname=target.hostname) as tls:
                result["HTTPS 인증서"] = f"검증 성공 · {tls.version()}"
    except ssl.SSLCertVerificationError:
        result["HTTPS 인증서"] = "SSL 인증서 오류 · 신뢰 체인, 호스트 이름, 유효기간 확인"
    except (ssl.SSLError, ValueError):
        result["HTTPS 인증서"] = "HTTPS 연결 실패 · TLS 또는 CA 확인"
    except OSError as exc:
        if result:
            result["HTTPS 인증서"] = "HTTPS 연결 실패"
        else:
            code = log.network_code(exc)
            result["TCP 443"] = log.MESSAGES[code]
            log.event("qradar_api",code,"ERROR")
            return result
    message = result["HTTPS 인증서"]
    code = "NETWORK" if "성공" in message else "CERT" if "SSL" in message else "TLS"
    log.event("qradar_api",code,"INFO" if code=="NETWORK" else "ERROR")
    return result


class Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                ("rest", ctypes.c_ulonglong * 5)]


def local_checks(port: int, pg_port: int):
    base = Path(os.environ.get("QRM_ROOT", os.getcwd()))
    data = Path(os.environ.get("QRM_DATA", base))
    result = {"실행 환경": platform.platform(), "CPU": platform.machine(),
              "Python": platform.python_version(), "TLS": ssl.OPENSSL_VERSION,
              "데이터 디스크 여유": f"{shutil.disk_usage(data).free / 2**30:.1f} GiB",
              "프록시": "직접 연결 · 환경 프록시 미사용" +
              (" (프록시 환경변수 감지)" if any(os.getenv(k) for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY")) else "")}
    if os.name == "nt":
        mem = Memory()
        mem.length = ctypes.sizeof(mem)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            result["메모리 여유 / 전체"] = f"{mem.available / 2**30:.1f} / {mem.total / 2**30:.1f} GiB"
        for dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
            try:
                ctypes.WinDLL(dll)
                result[dll] = "확인"
            except OSError:
                result[dll] = "시스템 또는 앱 경로에서 확인 필요"
    else:
        result["메모리"] = "컨테이너 환경 · VDI 호스트에서 별도 확인"
    for label, directory in (("실행 폴더 쓰기", base), ("데이터 폴더 쓰기", data)):
        try:
            with tempfile.TemporaryFile(dir=directory):
                result[label] = "가능"
        except OSError:
            result[label] = "읽기 전용 또는 제한됨"
    for label, number in (("웹", port), ("DB", pg_port)):
        with socket.socket() as sock:
            sock.settimeout(0.5)
            result[f"{label} · localhost {number}"] = "사용 중" if sock.connect_ex(("127.0.0.1",number)) == 0 else "응답 없음"
    docker = shutil.which("docker.exe") if os.name == "nt" else None
    result["Docker"] = "없음 또는 PATH 미등록 · 선택 사항" if os.name == "nt" else "호스트에서 별도 확인"
    if docker:
        try:
            test = subprocess.run([docker, "--host", "npipe:////./pipe/docker_engine", "version", "--format",
                                   "{{.Server.Version}}"], timeout=4, capture_output=True)
            result["Docker"] = "로컬 엔진 실행 중" if test.returncode == 0 else "설치됨 · 엔진 중지 또는 권한 제한"
        except (OSError, subprocess.TimeoutExpired):
            result["Docker"] = "설치됨 · 실행 상태 확인 필요"
    return result
