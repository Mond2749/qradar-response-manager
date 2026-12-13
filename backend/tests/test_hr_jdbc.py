import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.hr_jdbc import (
    JdbcRequest,
    JdbcWorkerError,
    load_approved_drivers,
    run_jdbc,
    validate_select,
)


def java_home():
    home = os.environ.get("QRM_JAVA_HOME")
    if home:
        return Path(home)
    javac = shutil.which("javac")
    return Path(javac).parent.parent if javac else None


@pytest.fixture
def fake_driver(tmp_path):
    home = java_home()
    suffix = ".exe" if os.name == "nt" else ""
    if home is None or not (home / "bin" / f"javac{suffix}").is_file():
        pytest.skip("Set QRM_JAVA_HOME to run isolated JDBC Worker tests.")
    javac = home / "bin" / f"javac{suffix}"
    jar_tool = home / "bin" / f"jar{suffix}"
    source = Path(__file__).parent / "fixtures" / "jdbc" / "FakeDriver.java"
    classes = tmp_path / "classes"
    classes.mkdir()
    subprocess.run(
        [str(javac), "-encoding", "UTF-8", "-d", str(classes), str(source)],
        check=True, capture_output=True, timeout=60,
    )
    driver_root = tmp_path / "drivers"
    driver_root.mkdir()
    driver_jar = driver_root / "fake-driver.jar"
    subprocess.run(
        [str(jar_tool), "--create", "--file", str(driver_jar), "-C", str(classes), "."],
        check=True, capture_output=True, timeout=60,
    )
    digest = hashlib.sha256(driver_jar.read_bytes()).hexdigest()
    return driver_root, driver_jar, digest


def request_for(fake_driver, **changes):
    root, jar, digest = fake_driver
    values = dict(
        jdbc_url="jdbc:fake:synthetic",
        driver_class="qrm.test.FakeDriver",
        driver_jar=jar,
        driver_root=root,
        expected_sha256=digest,
        username="synthetic-reader",
        password=SecretStr("synthetic-secret"),
        timeout_seconds=10,
        max_rows=10,
        sql="",
    )
    values.update(changes)
    return JdbcRequest(**values)


def test_worker_returns_synthetic_rows_as_strings(fake_driver):
    result = run_jdbc(request_for(fake_driver, sql="SELECT EMP_ID, EMP_NAME, DEPT_NAME, EMAIL FROM VW_EMPLOYEE"))
    assert result["database_product"] == "Synthetic JDBC"
    assert result["columns"] == ["EMP_ID", "EMP_NAME", "DEPT_NAME", "EMAIL"]
    assert result["types"] == ["VARCHAR"] * 4
    assert result["rows"] == [["000123", "Synthetic User", "Test Department", "user@example.invalid"]]
    assert result["rows"][0][0] == "000123"


def test_worker_connection_check_does_not_query_rows(fake_driver):
    result = run_jdbc(request_for(fake_driver))
    assert result["count"] == 0
    assert result["columns"] == []
    assert result["rows"] == []


def test_worker_stops_at_row_limit_without_returning_partial_data(fake_driver):
    request = request_for(fake_driver, max_rows=1, sql="SELECT EMP_ID FROM MANY_ROWS")
    with pytest.raises(JdbcWorkerError, match="JDBC_OPERATION_FAILED"):
        run_jdbc(request)


@pytest.mark.parametrize("sql", [
    "UPDATE VW_EMPLOYEE SET EMAIL='x'",
    "SELECT EMP_ID FROM VW_EMPLOYEE; DELETE FROM VW_EMPLOYEE",
    "SELECT EMP_ID FROM VW_EMPLOYEE -- comment",
    "SELECT EMP_ID INTO copied FROM VW_EMPLOYEE",
    "CALL refresh_view()",
])
def test_read_only_sql_rejects_mutation_and_multiple_statements(sql):
    with pytest.raises(ValueError):
        validate_select(sql)


def test_read_only_sql_allows_keywords_inside_literals():
    assert validate_select("SELECT 'delete' AS action FROM VW_EMPLOYEE") == (
        "SELECT 'delete' AS action FROM VW_EMPLOYEE"
    )


def test_jdbc_url_credentials_and_driver_hash_are_rejected(fake_driver):
    with pytest.raises(ValueError, match="URL"):
        run_jdbc(request_for(fake_driver, jdbc_url="jdbc:fake:synthetic;password=hidden"))
    with pytest.raises(ValueError, match="SHA-256"):
        run_jdbc(request_for(fake_driver, expected_sha256="0" * 64))


def test_worker_failures_do_not_return_driver_error_details(fake_driver):
    with pytest.raises(JdbcWorkerError) as error:
        run_jdbc(request_for(fake_driver, jdbc_url="jdbc:fake:fail"))
    assert "synthetic-secret" not in str(error.value)
    assert "jdbc:fake:fail" not in str(error.value)


def test_packaged_worker_classes_only_need_the_java_runtime(fake_driver, monkeypatch, tmp_path):
    home = java_home()
    javac = home / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    classes = tmp_path / "packaged-classes"
    classes.mkdir()
    source = Path(__file__).parents[1] / "jdbc" / "Worker.java"
    subprocess.run(
        [str(javac), "-encoding", "UTF-8", "-d", str(classes), str(source)],
        check=True, capture_output=True, timeout=60,
    )
    monkeypatch.setenv("QRM_JAVA_HOME", str(home))
    monkeypatch.setenv("QRM_JDBC_WORKER_CLASSES", str(classes))
    result = run_jdbc(request_for(fake_driver))
    assert result["database_product"] == "Synthetic JDBC"


def test_driver_jar_must_remain_inside_approved_directory(fake_driver, tmp_path):
    root, _, _ = fake_driver
    outside = tmp_path / "outside.jar"
    outside.write_bytes(b"synthetic")
    request = request_for(fake_driver, driver_jar=outside)
    with pytest.raises(ValueError, match="경로"):
        run_jdbc(request)


def test_driver_registry_requires_fixed_jar_name_and_matching_hash(fake_driver):
    root, jar, digest = fake_driver
    registry = root / "approved-drivers.json"
    entry = {
        "id": "synthetic",
        "name": "Synthetic Test Driver",
        "database_type": "Other",
        "driver_class": "qrm.test.FakeDriver",
        "version": "1.0-test",
        "jar": jar.name,
        "sha256": digest,
    }
    registry.write_text(json.dumps([entry]), encoding="utf-8")
    driver = load_approved_drivers(root)[0]
    assert driver.id == "synthetic" and driver.status == "승인됨"
    jar.write_bytes(jar.read_bytes() + b"changed")
    assert load_approved_drivers(root)[0].status == "SHA-256 불일치"


def test_driver_registry_rejects_path_traversal(fake_driver):
    root, _, digest = fake_driver
    registry = root / "approved-drivers.json"
    entry = {
        "id": "synthetic",
        "name": "Synthetic Test Driver",
        "database_type": "Other",
        "driver_class": "qrm.test.FakeDriver",
        "version": "1.0-test",
        "jar": "..\\outside.jar",
        "sha256": digest,
    }
    registry.write_text(json.dumps([entry]), encoding="utf-8")
    with pytest.raises(ValueError, match="registry"):
        load_approved_drivers(root)


def test_driver_registry_rejects_non_object_entries(fake_driver):
    root, _, _ = fake_driver
    (root / "approved-drivers.json").write_text(json.dumps([None]), encoding="utf-8")
    with pytest.raises(ValueError, match="registry"):
        load_approved_drivers(root)
