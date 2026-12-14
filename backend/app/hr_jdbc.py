import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pydantic import SecretStr


class JdbcWorkerError(Exception):
    pass


class JdbcWorkerTimeout(JdbcWorkerError):
    pass


@dataclass(frozen=True)
class ApprovedDriver:
    id: str
    name: str
    database_type: str
    driver_class: str
    version: str
    jar: Path
    sha256: str
    status: str


@dataclass(frozen=True)
class JdbcRequest:
    jdbc_url: str
    driver_class: str
    driver_jar: Path
    driver_root: Path
    expected_sha256: str
    username: str
    password: SecretStr
    timeout_seconds: int
    max_rows: int
    sql: str = ""
    java_home: str = ""
    worker_classes: str = ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_approved_drivers(driver_root: Path) -> list[ApprovedDriver]:
    if not driver_root.exists():
        return []
    root = driver_root.resolve(strict=True)
    manifest = root / "approved-drivers.json"
    if not manifest.exists():
        return []
    if manifest.resolve().parent != root or not manifest.is_file():
        raise ValueError("JDBC Driver registry 파일 경로를 확인하세요.")
    if manifest.stat().st_size > 64 * 1024:
        raise ValueError("JDBC Driver registry 파일 형식을 확인하세요.")
    try:
        entries = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("JDBC Driver registry 파일을 읽지 못했습니다.") from None
    if not isinstance(entries, list) or len(entries) > 100:
        raise ValueError("JDBC Driver registry 목록을 확인하세요.")
    approved = []
    identifiers = set()
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("JDBC Driver registry 항목을 확인하세요.")
        driver_id = item.get("id")
        name = item.get("name")
        database_type = item.get("database_type")
        driver_class = item.get("driver_class")
        version = item.get("version")
        filename = item.get("jar")
        digest = item.get("sha256")
        if (not isinstance(driver_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", driver_id)
                or driver_id in identifiers or not isinstance(name, str) or not 1 <= len(name) <= 120
                or not isinstance(database_type, str)
                or database_type not in {"Oracle", "Microsoft SQL Server", "MySQL", "MariaDB", "PostgreSQL", "Other"}
                or not isinstance(driver_class, str)
                or not re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", driver_class)
                or not isinstance(version, str) or not 1 <= len(version) <= 64
                or not isinstance(filename, str)
                or not re.fullmatch(r"[A-Za-z0-9._-]{1,120}\.jar", filename, re.IGNORECASE)
                or not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest)):
            raise ValueError("JDBC Driver registry 항목을 확인하세요.")
        identifiers.add(driver_id)
        jar = (root / filename).resolve()
        if root not in jar.parents or not jar.is_file() or jar.stat().st_size > 256 * 1024 * 1024:
            status = "파일 누락 또는 경로 오류"
        else:
            actual = _sha256(jar)
            status = "승인됨" if actual.casefold() == digest.casefold() else "SHA-256 불일치"
        approved.append(ApprovedDriver(driver_id, name, database_type, driver_class, version,
                                       jar, digest, status))
    return approved


def validate_select(sql: str) -> str:
    query = sql.strip()
    if not query or len(query) > 16000:
        raise ValueError("조회 SQL은 1~16,000자로 입력하세요.")
    if not re.match(r"(?is)^select\b", query):
        raise ValueError("단일 SELECT 문만 허용합니다.")
    quote = ""
    words = []
    current = []
    index = 0
    while index < len(query):
        char = query[index]
        if quote:
            if char == quote:
                if index + 1 < len(query) and query[index + 1] == quote:
                    index += 2
                    continue
                quote = ""
            elif quote == "]" and char == "]":
                quote = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            if current:
                words.append("".join(current).casefold())
                current.clear()
            quote = char
        elif char == "[":
            if current:
                words.append("".join(current).casefold())
                current.clear()
            quote = "]"
        elif char == ";" or query[index:index + 2] in ("--", "/*", "*/") or char == "#":
            raise ValueError("주석 및 여러 SQL 문장은 허용하지 않습니다.")
        elif char.isalnum() or char == "_":
            current.append(char)
        else:
            if current:
                words.append("".join(current).casefold())
                current.clear()
        index += 1
    if quote:
        raise ValueError("SQL 따옴표가 닫히지 않았습니다.")
    if current:
        words.append("".join(current).casefold())
    prohibited = {"insert", "update", "delete", "merge", "drop", "alter", "create",
                  "truncate", "call", "execute", "exec", "into", "grant", "revoke"}
    if prohibited.intersection(words):
        raise ValueError("변경, 프로시저, SELECT INTO 구문은 허용하지 않습니다.")
    return query


def _java_tools(java_home: str, worker_classes: str) -> tuple[str, str | None, Path | None]:
    home = java_home or os.environ.get("QRM_JAVA_HOME")
    suffix = ".exe" if os.name == "nt" else ""
    java = str(Path(home) / "bin" / f"java{suffix}") if home else shutil.which("java")
    javac = str(Path(home) / "bin" / f"javac{suffix}") if home else shutil.which("javac")
    classes_value = worker_classes or os.environ.get("QRM_JDBC_WORKER_CLASSES", "")
    classes = Path(classes_value).resolve() if classes_value else None
    if not java or not Path(java).is_file():
        raise JdbcWorkerError("JDBC Worker 실행에 필요한 Java Runtime을 찾지 못했습니다.")
    if classes:
        if not (classes / "qrm" / "jdbc" / "Worker.class").is_file():
            raise JdbcWorkerError("패키지된 JDBC Worker 파일을 찾지 못했습니다.")
        return java, None, classes
    if not javac or not Path(javac).is_file():
        raise JdbcWorkerError("개발 모드의 JDBC Worker 컴파일러를 찾지 못했습니다.")
    return java, javac, None


def _driver_file(request: JdbcRequest) -> Path:
    root = request.driver_root.resolve(strict=True)
    jar = request.driver_jar.resolve(strict=True)
    if root not in jar.parents or not jar.is_file() or jar.suffix.casefold() != ".jar":
        raise ValueError("등록된 JDBC Driver 경로를 확인하세요.")
    if jar.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("JDBC Driver는 256MB 이하만 등록할 수 있습니다.")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", request.expected_sha256):
        raise ValueError("등록된 JDBC Driver SHA-256 값이 올바르지 않습니다.")
    digest = _sha256(jar)
    if digest.casefold() != request.expected_sha256.casefold():
        raise ValueError("등록된 JDBC Driver의 SHA-256이 일치하지 않습니다.")
    return jar


def _worker_input(request: JdbcRequest, sql: str) -> str:
    values = {
        "driver_class": request.driver_class,
        "jdbc_url": request.jdbc_url,
        "user": request.username,
        "password": request.password.get_secret_value(),
        "timeout_seconds": str(request.timeout_seconds),
        "max_rows": str(request.max_rows),
        "sql": sql,
    }
    return "".join(
        f"{key}={base64.b64encode(value.encode('utf-8')).decode('ascii')}\n"
        for key, value in values.items()
    )


def _environment(java: str) -> dict[str, str]:
    allowed = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")
    environment = {key: os.environ[key] for key in allowed if key in os.environ}
    environment["PATH"] = str(Path(java).parent)
    return environment


def run_jdbc(request: JdbcRequest) -> dict:
    if not request.jdbc_url.startswith("jdbc:") or any(ord(char) < 32 for char in request.jdbc_url):
        raise ValueError("JDBC URL 형식을 확인하세요.")
    if re.search(r"(?i)(?:password|passwd|pwd|secret|token|username|user\s*id|uid)\s*=", request.jdbc_url):
        raise ValueError("비밀번호와 인증정보는 JDBC URL에 포함하지 마세요.")
    if not 1 <= request.timeout_seconds <= 120 or not 1 <= request.max_rows <= 10000:
        raise ValueError("타임아웃 또는 조회 건수 제한을 확인하세요.")
    if not re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", request.driver_class):
        raise ValueError("JDBC Driver Class 형식을 확인하세요.")
    sql = validate_select(request.sql) if request.sql else ""
    jar = _driver_file(request)
    java, javac, packaged_classes = _java_tools(request.java_home, request.worker_classes)
    source = None
    if not packaged_classes:
        source = Path(__file__).resolve().parents[1] / "jdbc" / "Worker.java"
        if not source.is_file():
            raise JdbcWorkerError("JDBC Worker 소스 파일을 찾지 못했습니다.")

    with tempfile.TemporaryDirectory(prefix="qrm-jdbc-") as directory:
        if packaged_classes:
            classes = packaged_classes
        else:
            try:
                assert source is not None
                compiled = subprocess.run(
                    [javac, "-encoding", "UTF-8", "-d", directory, str(source)],
                    capture_output=True, timeout=min(120, request.timeout_seconds + 30),
                    env=_environment(java), check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise JdbcWorkerError("JDBC Worker 컴파일을 완료하지 못했습니다.") from exc
            if compiled.returncode:
                raise JdbcWorkerError("JDBC Worker를 컴파일하지 못했습니다.")
            classes = Path(directory)
        classpath = os.pathsep.join((str(classes), str(jar)))
        try:
            process = subprocess.run(
                [java, "-cp", classpath, "qrm.jdbc.Worker"],
                input=_worker_input(request, sql), capture_output=True, text=True,
                encoding="utf-8", timeout=request.timeout_seconds + 5,
                env=_environment(java), check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise JdbcWorkerTimeout("JDBC 요청이 제한 시간을 초과했습니다.") from exc
        except OSError as exc:
            raise JdbcWorkerError("JDBC Worker를 실행하지 못했습니다.") from exc
    if process.returncode:
        raise JdbcWorkerError("JDBC Worker가 비정상 종료했습니다.")
    try:
        result = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise JdbcWorkerError("JDBC Worker 응답 형식이 올바르지 않습니다.") from exc
    if not isinstance(result, dict):
        raise JdbcWorkerError("JDBC Worker 응답 형식이 올바르지 않습니다.")
    if "error" in result:
        raise JdbcWorkerError(f"JDBC 연결 또는 조회 실패 ({result['error']}).")
    return result
