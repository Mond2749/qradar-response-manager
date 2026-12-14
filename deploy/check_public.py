"""공개 후보의 추적 파일·모든 참조의 Git 객체·배포 파일명과 평문 패턴을 검사한다."""
import argparse
import re
import subprocess
from pathlib import Path
import sys
from zipfile import ZipFile
import tarfile

patterns = {
    "private-key":rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "token":rb"(?:gh[pousr]_[A-Za-z0-9]{32,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16})",
    "credentials":rb"(?i)(?:postgres(?:ql)?|https?)://[^/\s:@]+:[^/\s@]+@",
    "secret":rb'''(?i)(?:password|sec_token|api_key|access_token)\s*[:=]\s*['"][\w.!?@#-]{20,}['"]''',
}
review = {
    "private-net":rb"(?<![\d.])(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}(?![\d.])",
    "mail":rb"[\w.+-]+@(?!example\.(?:invalid|com|org)|localhost)[\w.-]+\.[a-z]{2,}",
    "profile":rb"(?i)[a-z]:[\\/]users[\\/][^\\/\s]+",
    "local-label":"캔디탑스".encode(),
}
forbidden=re.compile(
    r"(?i)(?:^|/)(?:\.env(?!\.example$)(?:\.[^/]*)?|\.git|data|pgdata|backups?|logs?|secrets|uploads|attachments)(?:$|/)"
    r"|\.(?:xlsx?|xlsm|csv|sqlite3?|db|pfx|p12|pwd|key|dpapi|pem|dump|eml|msg|log|bak|jks|har|sql\.gz)$"
)
archives=re.compile(r"(?i)\.(?:zip|7z|tar|tar\.gz|tgz)$")
hits=set()
manual=set()
count=0


def check(name,data,*,repository=False):
    global count
    count+=1
    if forbidden.search(name) or (repository and archives.search(name)) or name.startswith("/") or ".." in Path(name).parts:
        hits.add(("path",name))
    if b"\x00" in data[:8192]:
        return
    for k,p in patterns.items():
        if re.search(p,data):
            hits.add((k,name))
    for k,p in review.items():
        if re.search(p,data):
            manual.add((k,name))


def git(*args):
    return subprocess.check_output(["git",*args])


def source(history=("--all",)):
    for f in git("ls-files","-co","--exclude-standard","-z").decode().split("\0"):
        if f and Path(f).is_file():
            check(f,Path(f).read_bytes(),repository=True)
    objects=git("rev-list","--objects",*history).splitlines()
    with subprocess.Popen(["git","cat-file","--batch"],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        for item in objects:
            key,_,name=item.partition(b" ")
            proc.stdin.write(key+b"\n")
            proc.stdin.flush()
            _,kind,size=proc.stdout.readline().split()
            data=proc.stdout.read(int(size))
            proc.stdout.read(1)
            if kind in (b"blob",b"commit",b"tag"):
                check(name.decode(errors="replace") or "commit:"+key.decode()[:9],data,repository=True)
        proc.stdin.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branches-tags",action="store_true",help="로컬 도구 체크포인트를 제외한 브랜치·태그 비교")
    parser.add_argument("archives",nargs="*")
    args=parser.parse_args()
    if args.branches_tags and args.archives:
        parser.error("Git 이력과 배포 파일 검사는 따로 실행하세요.")
    if args.branches_tags:
        source(("--branches","--remotes","--tags","HEAD"))
    elif not args.archives:
        source()
    for file in args.archives:
        if file.endswith(".zip"):
            with ZipFile(file) as z:
                for name in z.namelist():
                    check(name,z.read(name))
        else:
            with tarfile.open(file) as archive:
                for entry in archive:
                    if entry.isfile():
                        check(entry.name,archive.extractfile(entry).read() if entry.size<20000000 else b"")
    print("checked",count,"alerts",len(hits),"manual",len(manual))
    for k,n in sorted(hits):
        print("alert",k,n)
    for k,n in sorted(manual):
        print("review",k,n)
    sys.exit(bool(hits))
