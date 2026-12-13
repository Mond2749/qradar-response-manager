"""오프라인 Compose 내부에서만 실행한다."""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

import psycopg
import uvicorn

from app import diagnostics as log


def run():
    log.initialize()
    log.TRACE.set(log.new_id())
    action = sys.argv[1] if len(sys.argv)>1 else "start"
    check = action in ("diagnose","collect_logs")
    report = {"환경":"Linux 컨테이너", "Python":platform.python_version(),
              "디스크 여유":f"{shutil.disk_usage(log.folder()).free/2**30:.1f} GiB"}
    log.event("startup","EXEC",action=action,state="BEGIN")
    try:
        os.environ["POSTGRES_PASSWORD"] = Path("/run/secrets/db_password").read_text().strip()
        with psycopg.connect(host="postgres",dbname="qrm",user="qrm",
                             password=os.environ["POSTGRES_PASSWORD"],connect_timeout=3) as db:
            db.execute("SELECT 1")
        log.event("postgresql","DB",state="OK")
        report["PostgreSQL"]="연결 성공"
    except (OSError,psycopg.Error) as error:
        log.event("postgresql","DB_ERROR","ERROR",state="FAIL",exc=error)
        report["PostgreSQL"]="연결 실패 또는 중지"
        if not check:
            raise SystemExit(1) from None
    if check:
        try:
            with build_opener(ProxyHandler({})).open("http://backend:8000/api/v1/health",timeout=3) as res:
                report["Backend"]="실행 중" if res.status==200 else "응답 오류"
        except OSError:
            report["Backend"]="중지 또는 연결 실패"
        log.event("preflight","EXEC",action=action,state="OK")
        for label, value in report.items():
            print(label,value)
        for row in log.recent("error",maximum=5):
            print(row["time"],row["code"],row["message"])
        if action=="collect_logs":
            print("분석 자료", log.bundle(report,Path("/data/exports")))
        return
    for module,code,args in [("migration","MIGRATE",["alembic","upgrade","head"]),
                             ("migration","SEED",["app.seed"])]:
        if code=="SEED" and os.environ["QRM_PROFILE"]!="mock":
            continue
        log.event(module,code,state="BEGIN")
        result = subprocess.run([sys.executable,"-m",*args],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        if result.returncode:
            log.event(module,code,"ERROR",state="FAIL",exit=result.returncode,
                      cause=log.failure_cause(result.stderr))
            raise SystemExit(result.returncode)
        log.event(module,code,state="OK",exit=0)
    log.event("startup","SERVER",state="BEGIN")
    uvicorn.run("app.main:app",host="0.0.0.0",port=8000,access_log=False,proxy_headers=False)
    log.event("startup","STOP",state="OK",exit=0)


if __name__=="__main__":
    run()
