"""실행 도구와 서버 공용. 임의 문자열, 예외 본문, 요청·응답은 직렬화하지 않는다."""
import contextlib
import contextvars
import hashlib
import json
import os
import re
import sys
import threading
import traceback
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__ as VERSION

MODULES = ("startup", "preflight", "backend", "frontend", "postgresql", "migration",
           "qradar_api", "aql", "workflow", "collection", "error")
LEVELS = ("DEBUG", "INFO", "WARN", "ERROR")
MESSAGES = {
    "OK":"정상", "BEGIN":"실행 시작", "STOP":"종료 완료", "FILES":"필수 파일 확인",
    "PYTHON":"Python 런타임 확인", "DLL":"DLL 및 의존성 확인", "PORT":"포트 충돌 또는 사용 제한 확인",
    "PG_INIT":"PostgreSQL 초기화 또는 기존 DB 확인", "PG_START":"PostgreSQL 기동",
    "DB":"DB 연결 확인", "MIGRATE":"Alembic 마이그레이션", "SEED":"시연 데이터 준비",
    "SERVER":"Backend 실행", "WEB":"Frontend 파일 확인", "HEALTH":"Health 확인",
    "KEY":"사용자 프로필 및 DB 계정 키 확인", "BUSY":"기존 인스턴스 실행 중",
    "CONFIG":"설정 또는 실행 경로 확인", "EXEC":"스크립트 실행", "BACKUP":"백업",
    "INTEGRITY":"필수 파일 무결성 확인", "WRITE":"폴더 쓰기 확인", "STOPPING":"프로세스 종료",
    "RUNTIME":"서버 처리 오류", "CLIENT":"브라우저 실행 오류", "ASSET":"화면 리소스 로딩 오류",
    "FETCH":"브라우저 API 통신 오류", "HTTP":"HTTP 요청 처리", "DB_ERROR":"DB 연결 또는 쿼리 실패",
    "DNS":"DNS 이름 조회 실패", "ROUTE":"네트워크 경로 없음", "TCP":"TCP 연결 실패",
    "TLS":"HTTPS 연결 실패", "CERT":"SSL 인증서 검증 실패", "TIMEOUT":"응답 시간 초과",
    "CONNECT_TIMEOUT":"연결 시간 초과", "AUTH":"401 인증 실패", "DENIED":"403 권한 부족",
    "NOT_FOUND":"404 경로 또는 항목 없음", "VERSION":"API 버전 불일치", "THROTTLE":"429 요청 제한",
    "RANGE":"응답 페이지 범위 검증", "REMOTE":"QRadar 서버 오류", "JSON":"응답 JSON 파싱 오류", "MAPPING":"응답 필드 매핑 오류",
    "REQUEST":"요청 설정 또는 응답 형식 오류", "MIXED":"대상자 또는 범위 혼입 차단",
    "SEARCH":"검색 실행", "SEARCH_ERROR":"AQL 검색 실패", "CANCEL":"검색 취소",
    "CLEANUP":"임시 검색 정리", "PROBE":"연동 시험", "NETWORK":"TCP 및 인증서 점검",
    "PREVIEW":"수집 미리보기", "FAILED":"수집 실패", "COMPLETE":"수집 완료",
}
ENDPOINTS = {"/api/help/versions", "/api/analytics/rules", "/api/siem/offenses", "/api/siem/offenses/{id}",
             "/api/config/event_sources/log_source_management/log_sources", "/api/ariel/searches",
             "/api/ariel/searches/{id}", "/api/ariel/searches/{id}/results"}
ENUMS = {
    "cause":{"ACCESS","DISK","TIMEOUT","AUTH","REFUSED","REVISION","MISSING","DRIVER","CONSTRAINT"},
    "method":{"GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS"},
    "endpoint": ENDPOINTS, "mode":{"real","mock","empty"}, "action":{"start","stop","status","preflight",
        "diagnose","collect_logs","backup","auth","ariel","offenses","rules","sources","register"},
    "state":{"BEGIN","OK","FAIL","WAIT","WAITING","RUNNING","EXECUTE","SORTING","COMPLETED","CANCELED","TIMEOUT","ERROR"},
    "area":{"services","policies","offenses","subjects","employees","integration","rules","sources",
            "exceptions","aql","mock","sync","health","extraction","diagnostics"},
}
NUMBERS = {"status","exit","elapsed_ms","count","policy_id","port","failures","range_offset","range_limit","range_start","range_end","range_total","expected_count"}
TRACE = contextvars.ContextVar("request_trace", default="")
SEARCH = contextvars.ContextVar("search_trace", default="")
_LOCK = threading.Lock()


def new_id():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def folder():
    return Path(os.getenv("QRM_DATA", "data")) / "logs"


def limit(name, default, low, high):
    try:
        return max(low, min(high, int(os.getenv(name, default))))
    except ValueError:
        return default


def settings():
    level = os.getenv("LOG_LEVEL", "INFO").upper().replace("WARNING","WARN")
    return (level if level in LEVELS else "INFO", limit("QRM_LOG_MB",10,1,100),
            limit("QRM_LOG_BACKUPS",5,1,20))


def sanitized(row):
    # 동일한 허용 목록을 파일 기록, 웹 표시 및 분석 ZIP에 적용한다.
    if not isinstance(row, dict):
        return
    module, code, level = (row.get(k) for k in ("module","code","level"))
    if module not in MODULES or not isinstance(code,str) or code not in MESSAGES or level not in LEVELS:
        return
    if not isinstance(row.get("trace"),str) or not re.fullmatch(r"[a-f0-9]{32}",row["trace"]):
        return
    try:
        time = datetime.fromisoformat(row["time"]).astimezone(timezone.utc).isoformat(timespec="milliseconds")
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return
    out = dict(time=time, level=level, module=module, trace=row["trace"], code=code, message=MESSAGES[code])
    for key, value in row.items():
        if key in ENUMS and isinstance(value,str) and value in ENUMS[key]:
            out[key] = value
        elif key in NUMBERS and type(value) is int and abs(value) < 2**33:
            out[key] = value
        elif key in ("mixed","timeout","masked","mapping_error","header_present") and type(value) is bool:
            out[key] = value
        elif key == "version" and isinstance(value,str) and re.fullmatch(r"\d{1,3}(\.\d{1,3})?",value):
            out[key] = value
        elif key in ("search_trace","ariel_id") and isinstance(value,str) and re.fullmatch(
                r"[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|hash-[a-f0-9]{16}",value):
            out[key] = value
        elif key == "stack" and isinstance(value,str) and re.fullmatch(r"(?:[A-Za-z0-9_]+\.py:\d+ > ){0,11}[A-Za-z0-9_]+\.py:\d+",value):
            out[key] = value
    if out.get("state")=="FAIL" and level=="ERROR":
        out["message"] += " · 실패"
    return out


def search_id(value):
    value = str(value).lower()
    if re.fullmatch(r"[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value):
        return value
    return "hash-" + hashlib.sha256(value.encode()).hexdigest()[:16]


@contextlib.contextmanager
def exclusive(path):
    with _LOCK, (path/".rotate.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # 파일을 닫을 때 잠금도 해제한다.


def initialize():
    directory = folder()
    directory.mkdir(parents=True, exist_ok=True)
    for name in MODULES:
        path = directory/(name+".log")
        if not path.exists() and not path.is_symlink():
            path.touch(exist_ok=True)


def failure_cause(error):
    # 하위 도구의 표준 오류는 메모리에서 분류하고 원문은 버린다.
    if isinstance(error,PermissionError):
        return "ACCESS"
    if isinstance(error,FileNotFoundError):
        return "MISSING"
    if isinstance(error,ImportError):
        return "DRIVER"
    text = str(getattr(error,"stderr",None) or error).lower()
    for key, terms in (
        ("AUTH",("authentication failed","28p01")),
        ("ACCESS",("access is denied","permission denied","insufficientprivilege")),
        ("DISK",("no space left","disk full","not enough space")),
        ("REFUSED",("connection refused","actively refused")),
        ("TIMEOUT",("timeout","timed out")),
        ("REVISION",("locate revision","multiple head","revision identified")),
        ("CONSTRAINT",("integrityerror","constraint violation","uniqueviolation")),
        ("DRIVER",("dll load failed","modulenotfounderror"))
    ):
        if any(word in text for word in terms):
            return key


def event(module, code, level="INFO", *, exc=None, **fields):
    threshold, mb, backups = settings()
    if LEVELS.index(level) < LEVELS.index(threshold) and module!="startup":
        return
    if exc:
        fields["cause"] = failure_cause(exc)
    if exc and threshold == "DEBUG":
        fields["stack"] = " > ".join(Path(frame.filename).name + ":" + str(frame.lineno)
                                     for frame in traceback.extract_tb(exc.__traceback__, limit=-12))
    row = sanitized(dict(time=now(), module=module, level=level, code=code, trace=TRACE.get() or new_id(),
                         search_trace=SEARCH.get(), **fields))
    if not row:
        return
    payload = (json.dumps(row,ensure_ascii=False)+"\n").encode()
    try:
        directory = folder()
        directory.mkdir(parents=True, exist_ok=True)
        with exclusive(directory):
            for name in ([module,"error"] if level=="ERROR" and module!="error" else [module]):
                path = directory/(name+".log")
                if path.is_symlink():
                    continue
                if path.exists() and path.stat().st_size + len(payload) > mb * 1024**2:
                    for n in range(backups,0,-1):
                        previous = path if n==1 else Path(f"{path}.{n-1}")
                        if previous.exists():
                            previous.replace(f"{path}.{n}")
                with path.open("ab") as output:
                    output.write(payload)
    except OSError:
        print("QRM LOG_WRITE_FAILED", file=sys.stderr)


def recent(name, *, level="", start=None, end=None, query="", maximum=300):
    if name not in MODULES:
        raise ValueError("허용되지 않은 로그")
    rows = []
    for index in range(settings()[2]+1):
        path = folder()/(name+".log"+(f".{index}" if index else ""))
        if path.is_symlink() or not path.is_file():
            continue
        try:
            # 최신 블록부터 읽어 대용량 파일도 메모리 사용량을 제한한다.
            with path.open("rb") as stream:
                pos = stream.seek(0,2)
                tail = b""
                while pos:
                    n = min(pos,65536)
                    pos -= n
                    stream.seek(pos)
                    lines = (stream.read(n)+tail).split(b"\n")
                    tail = lines.pop(0)[:4096] if pos else b""
                    for line in reversed(lines):
                        if not line or len(line)>4096:
                            continue
                        try:
                            row = sanitized(json.loads(line))
                        except (ValueError,RecursionError):
                            continue
                        if not row or (level and row["level"]!=level):
                            continue
                        when = datetime.fromisoformat(row["time"])
                        if (start and when < start) or (end and when > end):
                            continue
                        if query and query.casefold() not in " ".join(map(str,row.values())).casefold():
                            continue
                        rows.append(row)
                        if len(rows)>=maximum:
                            return rows
        except OSError:
            continue
    return rows


def bundle(report, dest):
    """report에는 자체 진단기가 생성한 고정 항목과 판정만 전달한다."""
    dest.mkdir(parents=True, exist_ok=True)
    path = dest/("diagnosis-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".zip")
    level,mb,backups = settings()
    info = dict(version=VERSION, time=now(), checks=report, log_level=level, log_mb=mb, backups=backups,
                profile="mock" if os.getenv("QRM_PROFILE")=="mock" else "empty")
    from importlib.metadata import version, PackageNotFoundError
    info["dependencies"] = {}
    for pkg in ("fastapi","uvicorn","sqlalchemy","alembic","psycopg","httpx","pydantic","openpyxl"):
        try:
            value = version(pkg)
            info["dependencies"][pkg] = value if re.fullmatch(r"[\d.]{1,30}",value) else "***"
        except PackageNotFoundError:
            info["dependencies"][pkg] = "미설치"
    info["python"] = ".".join(map(str,sys.version_info[:3]))
    with zipfile.ZipFile(path,"x",zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnosis.json",json.dumps(info, ensure_ascii=False,indent=2))
        rows = recent("error",maximum=100)
        for row in rows:
            for key in ("stack","ariel_id","policy_id","port"):
                row.pop(key,None)
        z.writestr("errors.log","\n".join(json.dumps(r,ensure_ascii=False) for r in rows))
    return path


def network_code(exc):
    import socket
    import ssl
    import errno
    for _ in range(8):
        if not exc:
            break
        reason = str(exc).lower()
        if isinstance(exc,ssl.SSLCertVerificationError) or "certificate" in reason:
            return "CERT"
        if isinstance(exc,ssl.SSLError) or "ssl" in reason:
            return "TLS"
        if isinstance(exc,socket.gaierror) or any(label in reason for label in (
                "getaddrinfo","name resolution","name or service not known","11001")):
            return "DNS"
        if getattr(exc,"errno",None) in (errno.ENETUNREACH,errno.EHOSTUNREACH,10051,10065) or any(
                label in reason for label in ("no route","unreachable","10051","10065")):
            return "ROUTE"
        if isinstance(exc,TimeoutError):
            return "CONNECT_TIMEOUT"
        exc = exc.__cause__ or exc.__context__
    return "TCP"


def query_outcome(error):
    if not error:
        return "OK"
    if "버전" in error:
        return "VERSION"
    if "시간 초과" in error:
        return "TIMEOUT"
    if any(word in error for word in ("혼입","대상자 또는 탐지 범위","이름 충돌","동일 ID","_MISMATCH]","SOURCE_CONFLICT]","대상자 불일치")):
        return "MIXED"
    if any(word in error for word in ("필드","매핑","식별","응답 형식","응답 오류")):
        return "MAPPING"
    return "SEARCH_ERROR"


def query_end(code, policy, count, elapsed, ariel=None):
    event("aql",code,"INFO" if code=="OK" else "ERROR",policy_id=policy,count=count,
          elapsed_ms=elapsed,state="COMPLETED" if code=="OK" else "FAIL",masked=True,
          ariel_id=search_id(ariel) if ariel else None, timeout=code=="TIMEOUT",
          mixed=code=="MIXED",mapping_error=code=="MAPPING")
