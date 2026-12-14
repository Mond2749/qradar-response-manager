"""Windows x64 로컬 실행 도구. 프로세스 소유권 정보와 DB 비밀은 사용자별로 보관한다."""
import ctypes as c
import hashlib
import platform
from app import diagnostics as diag
import json
import msvcrt
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "pgsql/bin"
PY = ROOT / "python/python.exe"
APP = ROOT / "backend"
LOOP = "127.0.0.1"
SETTINGS = json.loads((ROOT / "portable.json").read_text("utf-8-sig"))
WEB, PG = int(SETTINGS["web_port"]), int(SETTINGS["postgres_port"])
if not (0 < WEB < 65536 and 0 < PG < 65536 and WEB != PG):
    raise SystemExit("웹과 DB 포트 설정을 확인하세요.")
URL = f"http://{LOOP}:{WEB}"
PROFILE = "mock" if "-mock" in [a.lower() for a in sys.argv] else "empty"
DATA = (ROOT / SETTINGS["data_root"]).resolve()
CLUSTER = DATA/"postgres"/PROFILE
CONFIG = DATA/"config"
LOG = DATA/"logs"
STATE = CONFIG/(PROFILE+".json")
KEY = CONFIG/(PROFILE+".dpapi")
HIDDEN = subprocess.CREATE_NO_WINDOW
kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.restype = c.c_void_p
for k in list(os.environ):
    if k.startswith(("QRADAR_", "PG", "POSTGRES_", "QRM_", "UVICORN_")):
        os.environ.pop(k)
os.environ.update(QRM_PROFILE=PROFILE, QRM_ROOT=str(ROOT), QRM_DATA=str(DATA),
                  QRM_STATIC_DIR=str(ROOT/"www"), QRM_SWAGGER_DIR=str(ROOT/"swagger"),
                  POSTGRES_HOST=LOOP, POSTGRES_DB="qrm", POSTGRES_USER="qrm_app",
                  POSTGRES_PORT=str(PG), BACKEND_PORT=str(WEB), QRADAR_MODE="mock",
                  LOG_LEVEL=str(SETTINGS.get("log_level","INFO")).upper(),
                  QRM_LOG_MB=str(SETTINGS.get("log_max_mb",10)),
                  QRM_LOG_BACKUPS=str(SETTINGS.get("log_backups",5)),
                  PATH=str(BIN)+";"+str(PY.parent)+";"+os.environ["PATH"])
os.environ["QRM_ENVIRONMENT"] = "mock" if PROFILE=="mock" else str(SETTINGS.get("QRM_ENVIRONMENT","validation"))
if SETTINGS.get("QRM_REPLY_EVIDENCE")=="1":
    os.environ["QRM_REPLY_EVIDENCE"]="1"
for option in ("QRM_SMTP_HOSTS","QRM_SMTP_CA","QRM_QRADAR_HOSTS","QRM_HR_JDBC_ENABLED",
               "QRM_HR_ALLOWED_HOSTS","QRM_JAVA_HOME","QRM_JDBC_DRIVER_DIR"):
    if PROFILE!="mock" and SETTINGS.get(option):
        os.environ[option]=str(SETTINGS[option])


ACTION = sys.argv[1]
diag.TRACE.set(diag.new_id())
os.environ["QRM_START_TRACE"] = diag.TRACE.get()
step = None


def record(code, state, exit_code=None, exc=None, **fields):
    modules = {"PG_INIT":"postgresql","PG_START":"postgresql","DB":"postgresql","KEY":"postgresql",
               "MIGRATE":"migration","SEED":"migration","WEB":"frontend","SERVER":"backend",
               "HEALTH":"backend","DLL":"preflight","PYTHON":"preflight","FILES":"preflight",
               "PORT":"preflight","INTEGRITY":"preflight","WRITE":"preflight"}
    target = modules.get(code,"startup")
    for name in dict.fromkeys(["startup",target]):
        diag.event(name,code,"ERROR" if state=="FAIL" else "INFO",state=state,exit=exit_code,
                   mode=PROFILE,action=ACTION,exc=exc,**fields)


def stage(code=None):
    global step
    if step:
        record(step,"OK",0)
    step = code
    if code:
        record(step,"BEGIN")


class Blob(c.Structure):
    _fields_ = [("length",c.c_uint32),("data",c.c_void_p)]


def protect(data, decrypt=False):
    source = Blob(len(data), c.cast(c.c_char_p(data),c.c_void_p))
    dest = Blob()
    call = c.windll.crypt32.CryptUnprotectData if decrypt else c.windll.crypt32.CryptProtectData
    if not call(c.byref(source), None, None, None, None, 1, c.byref(dest)):
        raise RuntimeError("Windows DPAPI 오류 · 최초 실행한 계정과 사용자 프로필을 확인하세요.")
    try:
        return c.string_at(dest.data, dest.length)
    finally:
        kernel.LocalFree(c.c_void_p(dest.data))


def credentials():
    if not KEY.exists():
        if CLUSTER.exists():
            raise RuntimeError("DB가 존재하나 계정 키가 없습니다. 복구 전 재초기화하지 않습니다.")
        encrypted = protect(json.dumps([secrets.token_urlsafe(36), secrets.token_urlsafe(36)]).encode())
        with KEY.open("xb") as out:
            out.write(encrypted)
    return json.loads(protect(KEY.read_bytes(), True))


def process_stamp(pid, exe):
    handle = c.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    if not handle.value:
        return None
    try:
        name, size = c.create_unicode_buffer(32768), c.c_uint32(32768)
        times = [c.c_uint64() for _ in range(4)]
        if (kernel.QueryFullProcessImageNameW(handle, 0, name, c.byref(size))
                and Path(name.value).resolve() == exe.resolve()
                and kernel.GetProcessTimes(handle, *(c.byref(x) for x in times))):
            return [pid, times[0].value, str(exe.resolve())]
    finally:
        kernel.CloseHandle(handle)


def owner(state, key):
    stamp = state.get(key)
    if not stamp:
        return False
    exe = PY if key == "api" else BIN/"postgres.exe"
    return process_stamp(stamp[0], exe) == stamp


def save(state):
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state), encoding="utf-8")
    temp.replace(STATE)


def health():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL+"/api/v1/health",timeout=2) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError):
        return False


def pgtool(name, *args, stderr=subprocess.PIPE, **kwargs):
    subprocess.run([str(BIN/(name+".exe")), *map(str,args)], check=True,
                   stdout=subprocess.DEVNULL, stderr=stderr, creationflags=HIDDEN, **kwargs)


def free_port(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((LOOP,port))
        except OSError:
            diag.event("preflight","PORT","ERROR",port=port,state="FAIL",exit=1)
            raise RuntimeError(f"포트 {port} 사용 중 또는 제한됨. portable.json을 확인하세요.") from None


def preflight(address=""):
    stage("FILES")
    for path in ("backend/alembic.ini","backend/migrations/env.py","tools/server.py","pgsql/share/postgres.bki",
                 "backend/app/main.py","pgsql/bin/postgres.exe","pgsql/bin/pg_ctl.exe"):
        if not (ROOT/path).is_file():
            raise RuntimeError("필수 파일 누락 " + path)
    stage("WEB")
    for path in ("www/index.html","swagger/swagger-ui.css","swagger/swagger-ui-bundle.js"):
        if not (ROOT/path).is_file():
            raise RuntimeError("필수 파일 누락 " + path)
    if not all(any((ROOT/"www/assets").glob("*."+ext)) for ext in ("js","css")):
        raise RuntimeError("화면 리소스 누락")
    stage("DLL")
    import alembic, fastapi, openpyxl, psycopg, sqlalchemy, uvicorn, pydantic_core
    from app.main import app
    from app.vdi import local_checks, check_https
    print("데이터 경로", DATA, "프로필", PROFILE)
    print("현재 관리자 토큰", bool(c.windll.shell32.IsUserAnAdmin()))
    print("Backend 모듈과 네이티브 Python 확장 로딩 성공")
    for name, value in local_checks(WEB, PG).items():
        print(name, "·", value)
    for dll in ("vcruntime140.dll","vcruntime140_1.dll","msvcp140.dll"):
        c.WinDLL(dll)
    for tool in ("postgres","pg_ctl","initdb","pg_dump","pg_restore","psql"):
        result = subprocess.check_output([BIN/(tool+".exe"), "--version"], creationflags=HIDDEN, timeout=15)
        print(result.decode(errors="replace").strip())
    stage()
    if ACTION=="preflight":
        stage("PORT")
        free_port(WEB)
        free_port(PG)
        stage()
    if address:
        stage("NETWORK")
        from app.qradar.options import Options
        ca = CONFIG/"ca.pem"
        result = check_https(address, Options(ca_pem=ca.read_text("ascii") if ca.exists() else ""))
        for name, value in result.items():
            print(name, "·", value)
        if "성공" not in result.get("HTTPS 인증서",""):
            raise RuntimeError("TCP 또는 인증서 확인 실패")


def stop(state):
    if owner(state,"api"):
        flag = CONFIG / ("stop-"+state["nonce"])
        flag.touch(exist_ok=True)
        for _ in range(100):
            if not owner(state,"api"):
                break
            time.sleep(.2)
        else:
            raise RuntimeError("Backend 종료 대기 시간 초과 · DB 유지")
        flag.unlink(missing_ok=True)
    if owner(state,"pg"):
        if int((CLUSTER/"postmaster.pid").read_text().splitlines()[0]) != state["pg"][0]:
            raise RuntimeError("DB 소유권이 다릅니다. 중지하지 않았습니다.")
        pgtool("pg_ctl","-D",CLUSTER,"-m","fast","-w","-t","60","stop")
    if any(owner(state, k) for k in ("api","pg")):
        raise RuntimeError("프로세스 종료 여부를 확인하세요.")
    save({})
    print("이 패키지의 실행 인스턴스 종료 확인", PROFILE)


def start(state):
    if any(owner(state,k) for k in ("api","pg")):
        stage("BUSY")
        raise RuntimeError("이미 실행 중입니다. 해당 프로필의 status 및 stop을 사용하세요.")
    preflight()
    import psycopg
    from psycopg import sql
    stage("PORT")
    free_port(WEB)
    free_port(PG)
    stage("KEY")
    admin, password = credentials()
    stage("PG_INIT")
    if not (CLUSTER/"PG_VERSION").is_file():
        if CLUSTER.exists() and any(CLUSTER.iterdir()):
            raise RuntimeError("기존 데이터 경로를 확인하세요. 자동 초기화하지 않습니다.")
        print("전용 DB 최초 초기화", PROFILE, flush=True)
        # Windows initdb는 암호를 파일 경로로 받는다. 사용자 임시 폴더에서만 생성하고 즉시 정리한다.
        with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", delete_on_close=False) as pw:
            pw.write(admin + "\n")
            pw.close()
            pgtool("initdb","-D",CLUSTER,"-U","postgres","--encoding=UTF8","--locale=C",
                   "--auth=scram-sha-256","--pwfile=" + pw.name)
    if (CLUSTER/"PG_VERSION").read_text().strip() != "17":
        raise RuntimeError("PostgreSQL 17 전용 DB가 아닙니다.")
    state = {"nonce": secrets.token_hex(24), "web": WEB, "port": PG}
    try:
        stage("PG_START")
        # A daemon can inherit a pipe and keep subprocess.run waiting after pg_ctl exits.
        with tempfile.TemporaryFile() as pg_error:
            try:
                pgtool("pg_ctl","-D",CLUSTER,"-l",os.devnull,"-o",f"-h {LOOP} -p {PG} -c jit=off",
                       "-w","-t","60","start",stderr=pg_error)
            except subprocess.CalledProcessError as error:
                pg_error.seek(0)
                raise subprocess.CalledProcessError(error.returncode,error.cmd,stderr=pg_error.read()) from error
        pid = int((CLUSTER/"postmaster.pid").read_text().splitlines()[0])
        state["pg"] = process_stamp(pid,BIN/"postgres.exe")
        if not state["pg"]:
            raise RuntimeError("DB 소유권 확인 실패")
        save(state)
        stage("DB")
        with psycopg.connect(host=LOOP,port=PG,dbname="postgres",user="postgres",password=admin,
                             connect_timeout=5,autocommit=True) as db:
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='qrm_app'").fetchone():
                db.execute(sql.SQL("CREATE ROLE qrm_app LOGIN PASSWORD {}").format(sql.Literal(password)))
            if not db.execute("SELECT 1 FROM pg_database WHERE datname='qrm'").fetchone():
                db.execute("CREATE DATABASE qrm OWNER qrm_app")
        with psycopg.connect(host=LOOP,port=PG,dbname="qrm",user="qrm_app",password=password,
                             connect_timeout=5) as db:
            db.execute("SELECT 1")
        os.environ["POSTGRES_PASSWORD"] = password
        ca = CONFIG/"ca.pem"
        if ca.is_file():
            os.environ["QRADAR_CA_FILE"] = str(ca)
        with open(os.devnull,"wb") as out:
            for cmd in [["alembic","upgrade","head"]] + ([["app.seed"]] if PROFILE=="mock" else []):
                stage("MIGRATE" if cmd[0]=="alembic" else "SEED")
                subprocess.run([PY,"-B","-m",*cmd],cwd=APP,stdout=out,stderr=subprocess.PIPE,check=True,creationflags=HIDDEN)
            stage("SERVER")
            child = subprocess.Popen([PY,"-B",ROOT/"tools/server.py", CONFIG/("stop-"+state["nonce"])],
                                     cwd=APP,stdin=subprocess.DEVNULL,stdout=out,stderr=out,creationflags=HIDDEN)
            state["api"] = process_stamp(child.pid,PY)
            if not state["api"]:
                raise RuntimeError("Backend 소유권 확인 실패")
            save(state)
        stage("HEALTH")
        for _ in range(150):
            if child.poll() is not None:
                break
            if health() and owner(state, "api"):
                stage()
                print("실행 완료", PROFILE, URL)
                return
            time.sleep(.3)
        raise RuntimeError("Backend 시작 실패")
    except BaseException:
        try:
            stop(state)
            record("STOPPING","OK",0)
        except Exception as cleanup:
            record("STOPPING","FAIL",1,cleanup)
        raise


def backup(state):
    if not owner(state,"pg") or state["port"] != PG:
        raise RuntimeError("실행 중인 해당 프로필의 DB가 필요합니다.")
    configured = SETTINGS["backup_directory"]
    if not configured and PROFILE != "mock":
        raise RuntimeError("승인된 사내 백업 경로를 portable.json의 backup_directory에 지정하세요.")
    folder = Path(configured) if configured else DATA/"backups"
    if not folder.is_absolute() or not folder.is_dir() or (PROFILE=="empty" and folder.resolve().is_relative_to(ROOT)):
        raise RuntimeError("승인된 외부 절대 경로를 확인하세요.")
    dest = folder / (PROFILE + datetime.now().strftime("-%Y%m%d-%H%M%S-%f.dump"))
    env = dict(os.environ, PGPASSWORD=credentials()[1])
    temp = dest.with_suffix(".partial")
    pgtool("pg_dump","-h",LOOP,"-p",PG,"-U","qrm_app","-w","-Fc","-f",temp,"qrm",env=env)
    subprocess.run(
        [BIN/"pg_restore.exe","-l",temp], stdout=subprocess.DEVNULL, check=True, creationflags=HIDDEN)
    temp.rename(dest)
    print("백업 성공", dest)


def integrity():
    import re
    expected = {"www/index.html","tools/server.py","tools/portable.py","backend/app/main.py",
                "python/python.exe","pgsql/bin/postgres.exe","backend/migrations/env.py"}
    failures = 0
    for line in (ROOT/"FILES.sha256").read_text("utf8").splitlines():
        digest, name = line.split("  ",1)
        if name=="portable.json" or not name.startswith(("python/","pgsql/","backend/","tools/","www/","swagger/")):
            continue
        file = (ROOT/name).resolve()
        if not file.is_relative_to(ROOT) or not re.fullmatch("[a-f0-9]{64}",digest):
            raise ValueError
        expected.discard(name)
        try:
            with file.open("rb") as handle:
                valid = hashlib.file_digest(handle,"sha256").hexdigest()==digest
        except OSError:
            valid = False
        if not valid:
            if failures<5:
                print("누락 또는 변경", name)
            failures += 1
    if expected or failures:
        raise ValueError


def diagnose(address):
    report = {}
    failures = 0

    def show(label, result):
        report[label] = result
        print(label, "·", result, flush=True)

    def check(label, code, fn):
        nonlocal failures
        try:
            fn()
            record(code,"OK",0)
            show(label,"정상")
        except Exception as exc:
            failures += 1
            record(code,"FAIL",1,exc)
            show(label,"실패 · "+code)

    show("프로그램 버전",diag.VERSION)
    show("Windows",platform.win32_ver()[1])
    show("CPU","x64" if platform.machine().upper()=="AMD64" else "기타")
    show("실행 권한","관리자" if c.windll.shell32.IsUserAnAdmin() else "일반 사용자")
    show("Python", platform.python_version())
    show("DB 보안 설정","사용자 DPAPI" if KEY.is_file() else "계정 키 없음")
    show("사용자 CA","설정됨" if (CONFIG/"ca.pem").is_file() else "미설정")
    show("백업 경로","설정됨" if SETTINGS.get("backup_directory") else "기본값")
    show("디스크 여유",f"{shutil.disk_usage(DATA).free/2**30:.1f} GiB")

    def write_test(folder):
        with tempfile.TemporaryFile(dir=folder):
            pass

    check("프로그램 경로 쓰기","WRITE",lambda:write_test(ROOT))
    check("데이터 경로 쓰기","WRITE",lambda:write_test(DATA))
    check("필수 파일 SHA-256","INTEGRITY",integrity)

    def dependencies():
        import alembic, fastapi, openpyxl, psycopg, sqlalchemy, uvicorn, pydantic_core
        from app.main import app

    check("Backend 의존성","DLL",dependencies)
    for name in ("vcruntime140.dll","vcruntime140_1.dll","msvcp140.dll"):
        check(name,"DLL",lambda:c.WinDLL(name))
    for tool in ("postgres","pg_ctl","initdb","pg_dump","pg_restore","psql"):
        check("PostgreSQL 17 · "+tool,"DLL",lambda:pgtool(tool,"--version",timeout=10))
    try:
        state = json.loads(STATE.read_text()) if STATE.is_file() else {}
        pg_up, api_up = owner(state,"pg"), owner(state,"api")
    except Exception:
        state = {}
        pg_up = api_up = False
        record("CONFIG","FAIL",1)
        show("프로세스 정보","손상 또는 읽기 실패")
        failures += 1
    for name, running, port, key in (("Backend",api_up,WEB,"web"),("PostgreSQL",pg_up,PG,"port")):
        show(name+" 프로세스","실행 중" if running else "중지 또는 소유권 미확인")
        if running and state.get(key)==port:
            show(name+" 포트","이 프로필 사용 중")
        else:
            check(name+" 포트 사용 가능","PORT",lambda:free_port(port))

    def database():
        import psycopg
        if state.get("port")!=PG or not KEY.is_file():
            raise ValueError
        with psycopg.connect(host=LOOP,port=PG,dbname="qrm",user="qrm_app",password=credentials()[1],
                             connect_timeout=3) as connection:
            connection.execute("SELECT 1")

    if pg_up:
        check("DB 연결","DB",database)
    else:
        show("DB 연결","미실행 · 프로세스 중지")
    if api_up:
        def probe():
            if state.get("web")!=WEB or not health():
                raise ValueError
        check("Health API","HEALTH",probe)
    else:
        show("Health API","미실행 · 프로세스 중지")
    if address:
        def network():
            from app.vdi import check_https
            from app.qradar.options import Options
            ca = CONFIG/"ca.pem"
            results = check_https(address,Options(ca_pem=ca.read_text("ascii") if ca.exists() else ""))
            for label, value in results.items():
                show(label,value)
            if "성공" not in results.get("HTTPS 인증서",""):
                raise ValueError
        check("QRadar 수동 점검","NETWORK",network)
    else:
        show("QRadar","미실행 · -QRadar 옵션으로 수동 확인")
    for row in diag.recent("error",maximum=5):
        print("최근 오류",row["time"],row["code"],row["message"],row["trace"])
    print("로그 위치",LOG)
    diag.event("preflight","EXEC","WARN" if failures else "INFO",failures=failures,action=ACTION)
    if ACTION=="collect_logs":
        print("분석 ZIP 생성 · 외부 전송 없음",diag.bundle(report, DATA/"exports"))
    if failures and ACTION=="diagnose":
        raise RuntimeError("실패 항목과 TROUBLESHOOTING.md를 확인하세요.")


def main():
    flags = [a.lower() for a in sys.argv[2:]]
    action = sys.argv[1]
    for folder in (CONFIG,LOG,DATA/"postgres",DATA/"exports",DATA/"backups"):
        folder.mkdir(parents=True, exist_ok=True)
    diag.initialize()
    stage("PYTHON")
    if sys.version_info[:2] != (3,14):
        raise RuntimeError("내장 Python 버전을 확인하세요.")
    stage("CONFIG")
    if action in ("diagnose","collect_logs"):
        stage()
        diagnose(sys.argv[flags.index("-qradar")+3] if "-qradar" in flags else "")
        return
    with (CONFIG/"instance.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        state = json.loads(STATE.read_text()) if STATE.is_file() else {}
        if action=="start":
            start(state)
            if "-nobrowser" not in flags:
                os.startfile(URL)
        elif action=="stop":
            stage("STOPPING")
            stop(state)
        elif action=="backup":
            stage("BACKUP")
            backup(state)
        elif action=="preflight":
            preflight(sys.argv[flags.index("-qradar")+3] if "-qradar" in flags else "")
        elif action=="status":
            print(PROFILE, "PostgreSQL", owner(state,"pg"), "Backend", owner(state,"api"),
                  "Health", owner(state,"api") and health(), URL)
        else:
            raise RuntimeError("지원하지 않는 작업입니다.")


if __name__ == "__main__":
    try:
        record("EXEC","BEGIN")
        main()
        stage()
        record("EXEC","OK",0)
    except Exception as error:
        code = step or "EXEC"
        result = getattr(error,"returncode",1) or 1
        record(code,"FAIL",result,error)
        record("EXEC","FAIL",1)
        print("실패", code, diag.MESSAGES[code], "· 종료 코드", result,
              "·", str(error) if isinstance(error, RuntimeError) else type(error).__name__,
              "· 로그", LOG/"startup.log", file=sys.stderr)
        sys.exit(1)
