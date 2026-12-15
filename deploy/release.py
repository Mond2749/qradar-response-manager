"""온라인 준비 후 실행. git에 추가되기 전인 승인된 작업 파일도 개발판에 포함한다."""
import base64
import email
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from prepare import BASE, BUILD, DOWNLOAD, ROOT, ORIGINS, digest

HERE = ROOT/"deploy"
CURRENT = json.loads((ROOT / "frontend/package.json").read_text("utf-8"))["version"]
RC = CURRENT.partition("-")[2].replace(".", "") or "stable"
PORTABLE = {"--rc-portable":RC,"--step6-portable": "step6", "--step8-portable": "step8", "--step10-portable": "step10"}.get(sys.argv[1]) if len(sys.argv) == 2 else None
OUT = BUILD/(f"{PORTABLE}-portable" if PORTABLE else "release")
if PORTABLE==RC and os.getenv("QRM_RC_BUILD"):
    OUT = Path(os.environ["QRM_RC_BUILD"]).resolve()/"windows"
PACKAGE_RUNTIME = Path(os.environ.get("QRM_PACKAGE_RUNTIME", BASE))
VERSION = CURRENT if PORTABLE==RC else f"0.2.0-{PORTABLE}" if PORTABLE else "0.1.0"
PRODUCT = f"qradar-response-manager-v{VERSION}"
OUT.mkdir(parents=True,exist_ok=True)
FRONT = BUILD/"frontbuild"
NPM = BUILD/"npm-cache/_cacache"
SWAGGER = DOWNLOAD/"swagger-ui-dist-5.36.0.tgz"


def read(p):
    return json.loads(p.read_text("utf-8-sig"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory():
    metadata = {"version": VERSION, "windows": [], "wheels": [], "npm": [], "docker": []}
    for f,(name,license,url,checksum) in ORIGINS.items():
        assert digest(DOWNLOAD/f)==checksum
        metadata["windows"].append(dict(name=name, source=url, sha256=checksum, license=license))
    downloads = {row["filename"]:row for f in (BUILD/"pypi").glob("*.json") for row in read(f)["urls"]}
    for f in sorted((BUILD/"wheelhouse").glob("*.whl")):
        data = downloads[f.name]
        assert digest(f)==data["digests"]["sha256"]
        with zipfile.ZipFile(f) as z:
            msg = email.message_from_bytes(z.read(next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))))
            license = msg.get("License-Expression") or msg.get("License") or " / ".join(
                c for c in msg.get_all("Classifier",[]) if c.startswith("License"))
            metadata["wheels"].append(dict(name=msg["Name"], version=msg["Version"], filename=f.name,
                source=data["url"], sha256=digest(f), license=license[:160] or "See distribution license"))
    assert len(metadata["wheels"]) == len((BUILD/"requirements.lock").read_text().splitlines())
    for key,pkg in read(FRONT/"package-lock.json")["packages"].items():
        if not key or not (FRONT/key/"package.json").exists():
            continue
        info = read(FRONT/key/"package.json")
        tarball = pkg if pkg.get("integrity") else read(FRONT/"package-lock.json")["packages"][key.rsplit("/node_modules/",1)[0]]
        algo, integrity = tarball["integrity"].split("-",1)
        val = base64.b64decode(integrity).hex()
        path = NPM/"content-v2"/algo/val[:2]/val[2:4]/val[4:]
        assert hashlib.new(algo,path.read_bytes()).hexdigest()==val, key
        metadata["npm"].append(dict(name=info["name"], version=info["version"], source=tarball["resolved"], bundled=tarball is not pkg,
                                    sha256=digest(path), license=pkg.get("license") or info.get("license")))
    ui = read(DOWNLOAD/"swagger.json")
    assert "sha512-"+base64.b64encode(hashlib.sha512(SWAGGER.read_bytes()).digest()).decode()==ui["dist"]["integrity"]
    metadata["swagger"] = dict(name=ui["name"], version=ui["version"], source=ui["dist"]["tarball"],
                               sha256=digest(SWAGGER), license=ui["license"])
    for line in (BUILD/"imageids.txt").read_text().splitlines():
        name,checksum = line.split()
        if name.startswith("postgres"):
            name = "qrm-vdi-postgres:17.12"
            source = "https://hub.docker.com/_/postgres · postgres:17 (17.12)"
            license = "PostgreSQL and Debian copyright notices"
        elif "api" in name:
            source = "https://hub.docker.com/_/python · python:3.14.11-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e"
            license = "PSF-2.0, Debian copyright notices, Docker Python manifest"
        else:
            source = "https://hub.docker.com/_/nginx · nginx:stable-alpine@sha256:f0727776f9401cbf050049551a438f4a5343b007220b14c9432af54a0bb9a849"
            license = "BSD-2-Clause, Alpine package licenses"
        metadata["docker"].append(dict(name=name,source=source,image_id=checksum,license=license))
    metadata["images_tar_sha256"] = digest(BUILD/"images.tar")
    metadata["linux_python_name_version_license"] = read(BUILD/"dockerpython.json")
    metadata["debian_packages"] = {key:(BUILD/f"debian-{key}.txt").read_text("utf-8-sig").splitlines()
                                    for key in ("pg","backend")}
    metadata["alpine_packages"] = [dict(line.split(":",1) for line in block.splitlines() if line.startswith(("P:","V:","L:","U:")))
                                    for block in (BUILD/"alpine-packages.txt").read_text("utf-8-sig").split("\n\n") if block.strip()]
    metadata["notes"] = "Windows runtime versions apply to Portable and dev. Node/npm and wheelhouse are dev-only. Image IDs cover Docker layers. Per-file hashes are in FILES.sha256."
    (OUT/"DEPENDENCIES.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding="utf8")
    print("SBOM",len(metadata["wheels"]),len(metadata["npm"]),flush=True)


def tree(folder, prefix=""):
    for f in sorted(folder.rglob("*")):
        if f.is_file() and not f.is_symlink() and "__pycache__" not in f.parts:
            yield prefix+f.relative_to(folder).as_posix(), f


def portable_metadata():
    """실행 파일과 UI의 입력 소스를 고정하고 현장 설정은 포함하지 않는다."""
    sources = [ROOT / name for name in ("frontend/package.json", "frontend/package-lock.json",
        "frontend/index.html", "frontend/tsconfig.json", "frontend/vite.config.ts", "deploy/release.py",
        "backend/alembic.ini", "backend/requirements.txt", "backend/jdbc/Worker.java")]
    for folder in ("backend/app", "backend/migrations", "frontend/src", "frontend/public", "deploy/windows"):
        sources.extend(p for _, p in tree(ROOT / folder)
                       if p.suffix in {".py",".mako",".tsx",".ts",".css",".svg",".ps1",".bat"}
                       or p.name == "portable.example.json")
    manifest = OUT / "SOURCE.sha256"
    manifest.write_text("".join(f"{digest(p)}  {p.relative_to(ROOT).as_posix()}\n"
                                for p in sorted(sources)), encoding="utf8")
    info = OUT / "BUILD_INFO.txt"
    info.write_text(f"QRadar Response Manager v{VERSION} · Windows x64 Portable\n"
                    f"SOURCE.sha256 · SHA-256 {digest(manifest)}\n"
                    "합성 검증용 · 최초 실행은 preflight.bat -Mock, start.bat -Mock\n", encoding="utf8")
    return {p.name:p for p in (manifest, info)}


def package(kind):
    files = {}
    for name in ("README_OFFLINE.md","API_REFERENCE.md"):
        files[name] = HERE/name
    for name in ("QRADAR_INTEGRATION.md","HANDOVER.md","TROUBLESHOOTING.md"):
        files[name] = ROOT/"docs"/name
    files["DEPENDENCIES.json"] = OUT/"DEPENDENCIES.json"
    if PORTABLE not in ("step8", "step10",RC):
        files["RELEASE_NOTES.md"] = ROOT/"RELEASE_NOTES.md"
    files[".env.example"] = ROOT/".env.example"
    files["licenses/pretendard.txt"] = DOWNLOAD/"pretendard-LICENSE.txt"
    for f in sorted((FRONT/"node_modules").rglob("LICENSE*")):
        if f.is_file():
            files["licenses/npm/"+f.relative_to(FRONT/"node_modules").as_posix()] = f
    if PORTABLE==RC:
        files.update(portable_metadata())
        files["RELEASE_NOTES.md"] = ROOT/"RELEASE_NOTES.md"
        files["HF9_VALIDATION.md"] = ROOT/"docs/HF9_VALIDATION.md"
        files["backend/jdbc/Worker.java"]=ROOT/"backend/jdbc/Worker.java"
        for name in ("COMPANY_VALIDATION_GUIDE.md","SMTP_INTEGRATION.md","JDBC_INTEGRATION.md","DEPLOYMENT.md","MOCK_QUICKSTART.md"):
            files[name]=ROOT/"docs"/name
    if kind=="docker-offline":
        files["images.tar"] = BUILD/"images.tar"
        for name in ("docker-api-copyright.txt","docker-pg-copyright.txt"):
            files["licenses/"+name] = BUILD/name
        files.update({p.name:p for p in (HERE/"docker").iterdir() if p.suffix in (".bat",".ps1",".yaml")})
    else:
        for name, path in tree(HERE/"windows"):
            if name == "portable.example.json":
                files["portable.json"] = path
            elif path.suffix in (".bat", ".ps1", ".py"):
                files[name] = path
        for folder in ("python","pgsql","swagger"):
            for name,p in tree(PACKAGE_RUNTIME/folder,folder+"/"):
                if "site-packages/bin/" in name or "site-packages/pip/" in name or "site-packages/pip-" in name:
                    continue
                if name.startswith("pgsql/") and ("/pgxs/" in name or re.search("plpython|plperl|pltcl",name,re.I)):
                    continue
                files[name]=p
        if PORTABLE:
            # The cached image context may predate the current migrations.
            files["backend/alembic.ini"] = ROOT/"backend/alembic.ini"
            for folder in ("app", "migrations"):
                for name, path in tree(ROOT/"backend"/folder, f"backend/{folder}/"):
                    if path.suffix in (".py", ".mako"):
                        files[name] = path
        else:
            files.update(tree(BUILD/"images/backend","backend/"))
        files["backend/requirements.txt"]=ROOT/"backend/requirements.txt"
        files.update(tree(ROOT/"frontend/dist","www/"))
        files["requirements.lock"] = BUILD/"requirements.lock"
        if kind=="offline-dev":
            files.update(tree(HERE/"dev"))
            files.update(tree(BUILD/"wheelhouse","wheelhouse/"))
            files.update(tree(BUILD/"node","node/"))
            for name,p in tree(NPM,"npm-cache/_cacache/"):
                if "/tmp/" not in name:
                    files[name]=p
            names = subprocess.check_output(["git","ls-files","-z","--cached","--others","--exclude-standard"],cwd=ROOT)
            for name in names.decode().split("\0"):
                if not name:
                    continue
                if name.split("/")[0] not in ("backend","frontend","docs","deploy") and name not in (
                        ".env.example",".gitignore","AGENTS.md","README.md","RELEASE_NOTES.md","compose.yaml","pytest.ini"):
                    raise ValueError("Unexpected source " + name)
                files[name]=ROOT/name
    manifest=[]
    dest=OUT/f"{PRODUCT}-{kind}.zip"
    with zipfile.ZipFile(dest,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for name,source in sorted(files.items()):
            if name.startswith(("data/","build/",".git/")) or name.endswith((".log",".dpapi",".pwd",".key",".pfx",".dump",".har",".sqlite",".xlsx")):
                raise ValueError(name)
            if Path(name).name.startswith(".env") and Path(name).name != ".env.example":
                raise ValueError(name)
            if source.stat().st_size > 50000000:
                z.write(source,name)
                checksum=digest(source)
            else:
                buf=source.read_bytes()
                if name in ("HANDOVER.md","QRADAR_INTEGRATION.md","README_OFFLINE.md","API_REFERENCE.md","MOCK_QUICKSTART.md"):
                    body=buf.decode("utf8").replace("../deploy/README_OFFLINE.md","README_OFFLINE.md")
                    body=body.replace("../README.md","README_OFFLINE.md").replace("../.env.example",".env.example")
                    body=body.replace("../.gitignore","README_OFFLINE.md").replace("STEP3.md#progress","README_OFFLINE.md")
                    body=body.replace("../docs/QRADAR_INTEGRATION.md","QRADAR_INTEGRATION.md")
                    body=body.replace("../docs/HANDOVER.md","HANDOVER.md")
                    body=body.replace("../docs/TROUBLESHOOTING.md","TROUBLESHOOTING.md")
                    body=body.replace("ROADMAP.md","README_OFFLINE.md").replace("STEP3.md","API_REFERENCE.md")
                    # 개발 저장소 전용 문서는 Portable에서 일반 텍스트로 표시한다.
                    body = re.sub(r"\[([^\]]+)\]\((?:\.\./(?:CHANGELOG|CONTRIBUTING)|PUBLIC_REVIEW)\.md\)",
                                  r"\1(소스 저장소)", body)
                    buf=body.encode("utf8")
                if name.endswith((".ps1",".bat")):
                    buf=buf.replace(b"\r\n",b"\n").replace(b"\n",b"\r\n")
                if name.endswith((".py",".json",".bat",".ps1",".md",".js",".ts",".tsx",".yaml")) and (b"Users\\" + Path.home().name.encode()) in buf:
                    raise ValueError("Local path in "+name)
                z.writestr(name,buf)
                checksum=sha(buf)
            if name != "portable.json":
                manifest.append(checksum+"  "+name)
        z.writestr("FILES.sha256","\n".join(manifest)+"\n")
    print(dest.name,len(manifest),dest.stat().st_size,flush=True)


def checksums():
    notes = "HANDOVER.md" if PORTABLE in ("step8", "step10",RC) else "RELEASE_NOTES.md"
    shutil.copy2(ROOT/("docs" if PORTABLE in ("step8", "step10",RC) else "")/notes, OUT/notes)
    names = (
        "DEPENDENCIES.json",
        notes,
        f"{PRODUCT}-windows-portable.zip",
        f"{PRODUCT}-docker-offline.zip",
        f"{PRODUCT}-offline-dev.zip",
    )
    if PORTABLE:
        names = names[:3]
    lines = [digest(OUT/name)+"  "+name for name in names]
    (OUT/"SHA256SUMS.txt").write_text("\n".join(lines)+"\n",encoding="ascii")


if __name__=="__main__":
    if PORTABLE and (OUT/f"{PRODUCT}-windows-portable.zip").exists():
        raise SystemExit("기존 패키지를 보존하세요. QRM_RC_BUILD에 새 폴더를 지정하세요.")
    inventory()
    kinds = ["windows-portable"] if PORTABLE else sys.argv[1:]
    for kind in kinds or ["windows-portable","docker-offline","offline-dev"]:
        package(kind)
    checksums()
