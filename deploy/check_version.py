"""현재 버전 대조. --next-rc를 명시할 때만 다음 후보 번호를 기록한다."""
import argparse
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def check(root, ref=""):
    package = json.loads((root / "frontend/package.json").read_bytes())
    value = package["version"]
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}(?:-rc\.[1-9]\d*(?:-hotfix\.[1-9]\d*)?)?", value):
        raise ValueError("지원하는 버전 표기는 X.Y.Z 또는 X.Y.Z-rc.N[-hotfix.M]입니다.")
    lock = json.loads((root / "frontend/package-lock.json").read_bytes())
    if lock["version"] != value or lock["packages"][""]["version"] != value:
        raise ValueError("frontend/package-lock.json 버전 불일치")
    for path, pattern, expected in (
        ("backend/app/__init__.py", r'^__version__ = "([^"]+)"$', [value]),
        ("deploy/linux/compose.yaml", r'^ +image: qrm-([\w-]+:[^\s]+)$',
         [f"{service}:{value}" for service in ("api", "postgres", "proxy")]),
        ("deploy/linux/Dockerfile", r"^FROM qrm-postgres:(\S+) AS pgtools$", [value]),
    ):
        found = re.findall(pattern, (root / path).read_text("utf-8"), re.M)
        if sorted(found) != expected:
            raise ValueError(f"{path} 버전 불일치 · v{value} 확인 필요")
    if ref.startswith("refs/tags/"):
        if ref != f"refs/tags/v{value}":
            raise ValueError("Git 태그와 소스 버전 불일치")
        for path in ("CHANGELOG.md", "RELEASE_NOTES.md"):
            if not re.search(r"^##? (?:QRadar Response Manager )?v" + re.escape(value) + r"(?=\s|$)",
                             (root / path).read_text("utf-8"), re.M):
                raise ValueError(f"{path}에 릴리스 제목이 없습니다.")
    return value


def next_rc(root):
    old = check(root)
    base, sep, number = old.partition("-rc.")
    if not sep:
        raise ValueError("정식 버전에서는 새 버전 범위를 먼저 결정하세요.")
    new = f"{base}-rc.{int(number.partition('-hotfix.')[0]) + 1}"
    changes = {}
    for name, count in (("frontend/package.json", 1), ("frontend/package-lock.json", 2),
                        ("backend/app/__init__.py", 1), ("deploy/linux/Dockerfile", 1),
                        ("deploy/linux/compose.yaml", 3)):
        path = root / name
        content = path.read_bytes()
        # 패키지 잠금 파일의 같은 버전을 가진 외부 의존성은 변경하지 않는다.
        if name == "frontend/package.json":
            key = rb'("version"\s*:\s*")'
        elif name.endswith(".json"):
            key = rb'("name"\s*:\s*"qradar-response-manager",\s*"version"\s*:\s*")'
        elif name.endswith(".py"):
            key = b'(__version__ = ")'
        else:
            key = rb'(qrm-(?:postgres|api|proxy):)'
        result, matched = re.subn(key + re.escape(old.encode()) + rb'(?=["\s]|$)',
                                  lambda m: m[1] + new.encode(), content)
        if matched != count:
            raise ValueError(f"{name} 버전 위치를 확인하세요. 변경을 중단합니다.")
        changes[path] = result
    for path, content in changes.items():
        path.write_bytes(content)
    return check(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--next-rc", action="store_true", help="후보 번호를 한 단계 증가")
    args = parser.parse_args()
    try:
        if args.next_rc and os.getenv("CI"):
            raise ValueError("CI에서는 버전을 변경할 수 없습니다.")
        current = next_rc(ROOT) if args.next_rc else check(ROOT, os.getenv("GITHUB_REF", ""))
    except (KeyError, ValueError, OSError) as exc:
        raise SystemExit(str(exc))
    print(f"QRadar Response Manager v{current} 버전 일치")
