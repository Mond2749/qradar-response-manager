"""검증한 이미지와 명시한 문서만 오프라인 반입한다."""
import os
import hashlib
import json
import shutil
import tarfile
import zipfile
from pathlib import Path

root=Path(__file__).resolve().parents[2]
build=root/"build"
candidate=Path(os.environ["QRM_RC_BUILD"]).resolve() if os.getenv("QRM_RC_BUILD") else None
linux=(candidate or build/"rc")/"linux"
version=json.loads((root/"frontend/package.json").read_text("utf8"))["version"]
profile=version.partition("-")[2].replace(".", "") or "stable"
release=(candidate or build)/f"v{version}"
release.mkdir(exist_ok=True)
win=candidate/"windows" if candidate else build/f"vdi/{profile}-portable"
base=f"qradar-response-manager-v{version}"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file,"sha256").hexdigest()


def put(path,value):
    path.write_text(value,encoding="utf8",newline="\n")


def create():
    shutil.copy2(win/(base+"-windows-portable.zip"),release)
    files={k:linux/k for k in ("compose.yaml","nginx.conf","images.tar","imageids.txt","python-sbom.json")}
    for key in ["DEPLOYMENT","COMPANY_VALIDATION_GUIDE","HANDOVER","JDBC_INTEGRATION","SMTP_INTEGRATION","MOCK_QUICKSTART"]:
        files[key+".md"]=root/"docs"/(key+".md")
        shutil.copy2(files[key+".md"],release)
    for key in ["RELEASE_NOTES.md","SECURITY.md","THIRD_PARTY.md"]:
        files[key]=root/key
        shutil.copy2(root/key,release)
    for name in ["docker-api-copyright.txt","docker-pg-copyright.txt","alpine-packages.txt"]:
        files[name]=build/"vdi"/name
    with zipfile.ZipFile(build/"rc/pg.jar") as archive:
        (linux/"pgjdbc-LICENSE.txt").write_bytes(archive.read("META-INF/LICENSE"))
    files["pgjdbc-LICENSE.txt"]=linux/"pgjdbc-LICENSE.txt"
    sbom=json.loads((win/"DEPENDENCIES.json").read_text("utf8"))
    if sbom["version"] != version:
        raise ValueError("Windows와 Linux 패키지의 버전이 다릅니다.")
    sbom["docker"]=[{"name":f"qrm-{k}:{version}","id":v} for k,v in zip(["api","proxy","postgres"],
        (linux/"imageids.txt").read_text().splitlines(),strict=True)]
    sbom["images_tar_sha256"]=digest(linux/"images.tar")
    sbom["jdbc"]={"driver":"pgJDBC 42.7.15","hash":digest(build/"rc/pg.jar"),"jdk":"Temurin 21.0.13.1+2"}
    sbom["notes"]="Linux runtime inventory in python-sbom.json and imageids.txt. Windows ZIP has historical base image metadata. See this manifest for RC image digests."
    files["SBOM.json"]=release/"SBOM.json"
    put(files["SBOM.json"],json.dumps(sbom,ensure_ascii=False,indent=2))
    put(linux/"FILES.sha256","".join(digest(path)+"  "+key+"\n" for key,path in files.items()))
    files["FILES.sha256"]=linux/"FILES.sha256"
    dest=release/(base+"-linux-offline.tar.gz")
    def clean(info):
        info.uid=info.gid=0
        info.uname=info.gname=""
        info.mode=0o644
        return info
    with tarfile.open(dest,"w:gz",compresslevel=1) as tar:
        for k,p in files.items():
            tar.add(p,arcname=k,recursive=False,filter=clean)
    with tarfile.open(dest) as tar:
        assert set(tar.getnames())==set(files)
        for entry in tar:
            assert hashlib.file_digest(tar.extractfile(entry),"sha256").hexdigest()==digest(files[entry.name])
    print("verified",len(files),dest.stat().st_size)


if __name__=="__main__":
    create()
