from pathlib import Path
import shutil,json,hashlib
import sys
base=Path(sys.argv[1])
if base.exists():
    raise SystemExit("새 이미지 빌드 폴더를 지정하세요.")
base.mkdir(parents=True)
for path in ["app","migrations","jdbc"]:
    for source in Path("backend",path).rglob("*"):
        if source.suffix in (".py",".mako",".java"):
            (base/source.parent).mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,base/source)
for source,target in [("backend/alembic.ini","backend/alembic.ini"),("deploy/docker/entry.py","entry.py"),("deploy/linux/Dockerfile","Dockerfile")]:
    shutil.copy2(source,base/target)
for source,target in [("frontend/dist","www"),("build/vdi/runtime-package-20261213/swagger","swagger")]:
    shutil.copytree(source,base/target,dirs_exist_ok=True)
drivers=base/"drivers"
drivers.mkdir(exist_ok=True)
jar=drivers/"pg.jar"
driver=Path(sys.argv[2])
if hashlib.sha256(driver.read_bytes()).hexdigest()!="9776fca62dfc84f312d5c1aff9791f6f3cf56d518a8eca4a3a8dca7a95ef8881":
    raise SystemExit("승인된 pgJDBC 체크섬을 확인하세요.")
shutil.copy2(driver,jar)
(drivers/"approved-drivers.json").write_text(json.dumps([dict(id="pg",name="PostgreSQL",database_type="PostgreSQL",driver_class="org.postgresql.Driver",version="42.7.15",jar="pg.jar",sha256=hashlib.sha256(jar.read_bytes()).hexdigest())]))
