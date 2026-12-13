"""온라인 수집한 원본은 build/vdi에만 두고 깨끗한 배포 트리를 생성한다."""
import hashlib
import json
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/vdi"
DOWNLOAD = BUILD / "downloads"
BASE = BUILD / "runtime"
ORIGINS = {
    "python.zip": ("CPython 3.14.11", "PSF-2.0", "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
                   "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"),
    "node.zip": ("Node.js 26.15.0", "MIT + bundled licenses", "https://nodejs.org/dist/v26.15.0/node-v26.15.0-win-x64.zip",
                 "879421a4c4fc4c77a55c8e12ac1e1dadb3c4d4a52292d89d86a853468ba97f53"),
    "pg.zip": ("PostgreSQL 17.12-4", "PostgreSQL + bundled licenses", "https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip",
               "a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08"),
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare():
    for file, (_, _, _, expected) in ORIGINS.items():
        if digest(DOWNLOAD / file) != expected:
            raise ValueError(file)
    BASE.mkdir()
    with zipfile.ZipFile(DOWNLOAD / "python.zip") as z:
        z.extractall(BASE / "python")
    (BASE / "python/python314._pth").write_text("python314.zip\n.\nLib/site-packages\n../backend\n../tools\n", encoding="ascii")
    with zipfile.ZipFile(DOWNLOAD / "pg.zip") as z:
        for name in z.namelist():
            p = Path(name)
            if name.startswith("pgsql/bin/"):
                if p.name.startswith(("wx", "stackbuilder", "test")):
                    continue
                if p.suffix == ".exe" and p.stem not in {"postgres","initdb","pg_ctl","pg_dump","pg_restore","pg_isready","psql"}:
                    continue
            elif not name.startswith(("pgsql/share/", "pgsql/lib/", "pgsql/server_", "pgsql/commandlinetools_")):
                continue
            z.extract(name, BASE)
    with zipfile.ZipFile(DOWNLOAD / "node.zip") as z:
        z.extractall(BUILD)
    (BUILD / "node-v26.15.0-win-x64").rename(BUILD / "node")
    ui = BASE / "swagger"
    ui.mkdir()
    with tarfile.open(DOWNLOAD / "swagger-ui-dist-5.36.0.tgz") as tar:
        for name in ("LICENSE", "NOTICE", "swagger-ui.css", "swagger-ui-bundle.js", "swagger-ui-bundle.js.LICENSE.txt"):
            if "package/" + name in tar.getnames():
                (ui/name).write_bytes(tar.extractfile("package/"+name).read())
    subprocess.run([str(BASE/"python/python.exe"), "-B", str(ROOT/"deploy/windows/tools/install.py"),
                    str(BUILD/"wheelhouse"), str(BUILD/"requirements.lock")], check=True)


if __name__ == "__main__":
    prepare()
