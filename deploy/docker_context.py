import shutil
from prepare import ROOT, BUILD, BASE

context = BUILD/"images"
context.mkdir(exist_ok=True)
for folder in ("backend", "www", "swagger"):
    target = context/folder
    if target.exists():
        shutil.rmtree(target)
for folder in ("app","migrations"):
    shutil.copytree(ROOT/"backend"/folder, context/"backend"/folder, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*", "*.pem", "*.crt", "*.key"))
shutil.copy2(ROOT/"backend/alembic.ini",context/"backend")
for item in ("Dockerfile.api","Dockerfile.web","nginx.conf","entry.py"):
    shutil.copy2(ROOT/"deploy/docker"/item,context)
shutil.copy2(BUILD/"linux.lock",context)
shutil.copytree(ROOT/"frontend/dist",context/"www")
shutil.copytree(BASE/"swagger",context/"swagger",dirs_exist_ok=True)
