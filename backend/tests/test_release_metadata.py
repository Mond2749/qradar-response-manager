"""배포 번호 변경과 공개 전 검사는 복사본과 가상 경로에서 검증한다."""
import json
import shutil

import pytest

from deploy import check_public
from deploy.check_version import ROOT, check, next_rc


def test_candidate_versions(tmp_path):
    current = check(ROOT)
    for file in ("backend/app/__init__.py", "frontend/package.json", "frontend/package-lock.json",
                 "deploy/linux/compose.yaml", "deploy/linux/Dockerfile", "CHANGELOG.md", "RELEASE_NOTES.md"):
        target = tmp_path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / file, target)
    lock = tmp_path / "frontend/package-lock.json"
    data = json.loads(lock.read_bytes())
    data["packages"]["node_modules/synthetic"] = {"version": current}
    lock.write_text(json.dumps(data), encoding="utf-8")
    if "-rc." not in current:
        with pytest.raises(ValueError):
            next_rc(tmp_path)
        return
    base, number = current.partition("-hotfix.")[0].rsplit(".", 1)
    expected = f"{base}.{int(number) + 1}"
    assert next_rc(tmp_path) == expected
    assert json.loads(lock.read_bytes())["packages"]["node_modules/synthetic"]["version"] == current
    with pytest.raises(ValueError, match="태그"):
        check(tmp_path, f"refs/tags/v{current}")
    for name in ("CHANGELOG.md", "RELEASE_NOTES.md"):
        (tmp_path / name).write_text(f"## v{expected}\n", encoding="utf-8")
    assert check(tmp_path, f"refs/tags/v{expected}") == expected
    compose = tmp_path / "deploy/linux/compose.yaml"
    compose.write_bytes(compose.read_bytes().replace(expected.encode(), current.encode(), 1))
    with pytest.raises(ValueError, match="compose.yaml"):
        next_rc(tmp_path)
    assert json.loads(lock.read_bytes())["version"] == expected


def test_public_paths(monkeypatch):
    hits = set()
    monkeypatch.setattr(check_public, "hits", hits)
    monkeypatch.setattr(check_public, "count", 0)
    blocked = [".env.local", "backend/.env.production", "demo.db", "evidence.zip",
               "pgdata/config", "data/sample", "test.har", "docs/upload.xlsx"]
    for path in [*blocked, ".env.example", "frontend/src/navigation.ts"]:
        check_public.check(path, b"", repository=True)
    assert hits == {("path", path) for path in blocked}
