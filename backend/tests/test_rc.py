import pytest
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.models import Audit, Subject
from app.api.v1 import operations

pytestmark=pytest.mark.anyio


async def test_access(application,api,engine):
    application.state.fixture=False
    assert (await api.get("reviews/1")).status_code==401
    assert (await api.get("access/session")).json()["initial"]
    from app.access import bootstrap
    import secrets
    credentials={"name":"demo","password":secrets.token_hex(16),"setup":bootstrap().read_text()}
    assert (await api.post("access/login",json=credentials)).status_code==403
    api.headers.update({"x-qrm":"1"})
    assert (await api.post("access/login",json=credentials)).is_success
    assert (await api.get("ops")).is_success
    assert (await api.get("access/users")).json()==[{"name":"demo","role":"admin","enabled":True,"version":0}]
    assert (await api.get("mail/history")).json()==[]
    assert (await api.put("mail/recipients",json={"domains":["example.invalid"],"tests":[],"required_addresses":[]})).is_success
    for role in ["viewer","operator"]:
        assert (await api.post("access/users",json={**credentials,"name":role,"role":role})).is_success
    for role in ["viewer","operator"]:
        await api.post("access/logout")
        assert (await api.post("access/login",json={**credentials,"name":role})).is_success
        assert (await api.get("reviews")).status_code==(200 if role=="operator" else 403)
        assert (await api.get("mail/1/archive/1")).status_code==(404 if role=="operator" else 403)
        assert (await api.get("access/users")).status_code==403
        assert (await api.get("mail/history")).status_code==(200 if role=="operator" else 403)
        assert (await api.put("mail/recipients",json={})).status_code==403
        assert (await api.put("mail/settings",json={})).status_code==403
        assert (await api.get("ops")).status_code==403
        assert (await api.post("ops/run",json=[])).status_code==403
    with Session(engine) as db:
        entries = [a.data for a in db.scalars(select(Audit))]
        assert credentials["password"] not in str(entries)
        assert any(a["actor"]=="viewer" and a["method"]=="GET" and a["status"]==403 for a in entries)
        assert any(a["actor"]=="operator" and a["status"]==404 and a["target"]=={"key":"1","dispatch":"1"}
                   for a in entries)


async def test_account_controls(application,api,engine):
    import secrets
    import httpx
    from app.access import bootstrap
    application.state.fixture=False
    api.headers.update({"x-qrm":"1"})
    await api.get("access/session")
    pwd=secrets.token_hex(16)
    initial={"name":"demo-manager","password":pwd,"setup":bootstrap().read_text()}
    for reserved in ["Admin","ROOT","qRaDaR"]:
        assert (await api.post("access/login",json={**initial,"name":reserved})).status_code==422
    assert (await api.post("access/login",json=initial)).is_success
    worker={"name":"review-user","password":secrets.token_hex(16),"role":"operator"}
    assert (await api.post("access/users",json={**worker,"name":"root","role":"admin"})).status_code==422
    assert (await api.post("access/users",json=worker)).is_success
    change={"role":"viewer","enabled":True,"version":0}
    assert (await api.put("access/users/demo-manager",json=change)).status_code==409
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url=api.base_url,headers={"x-qrm":"1"}) as user:
        assert (await user.post("access/login",json=worker)).is_success
        assert (await user.get("reviews")).is_success
        assert (await user.put("access/users/review-user",json={**change,"role":"admin"})).status_code==403
        assert (await api.put("access/users/review-user",json=change)).is_success
        assert (await user.get("reviews")).status_code==401
        assert (await api.put("access/users/review-user",json=change)).status_code==409
        assert (await user.post("access/login",json=worker)).json()["role"]=="viewer"
        assert (await user.get("reviews")).status_code==403
        new_password=secrets.token_hex(16)
        assert (await api.put("access/users/review-user",json={**change,"version":1,"enabled":False,"password":new_password})).is_success
        assert (await user.post("access/login",json={**worker,"password":new_password})).status_code==401
        assert (await api.put("access/users/review-user",json={**change,"version":2})).is_success
        assert (await user.post("access/login",json=worker)).status_code==401
        assert (await user.post("access/login",json={**worker,"password":new_password})).is_success
    with Session(engine) as db:
        entries=[a.data for a in db.scalars(select(Audit))]
        assert any(a.get("password_reset") for a in entries)
        assert new_password not in str(entries)


async def test_scheduler_and_export(application,api,engine,monkeypatch):
    from datetime import datetime,timezone
    application.state.qradar.now=datetime.now(timezone.utc)
    assert (await api.put("ops/schedule",json={"minutes":10,"window":6,"retries":0})).is_success
    assert (await api.post("ops/run",json=[])).is_success
    result=(await api.get("ops")).json()["schedule"]
    assert result["result"]=="완료",result
    with Session(engine) as db:
        people=list(db.scalars(select(Subject)))
        assert people and all(not p.review for p in people)
    assert (await api.post("ops/run",json=[])).is_success
    result=(await api.get("ops")).json()["schedule"]
    assert result["counts"]["duplicate"]>=1
    monkeypatch.setattr(operations.c,"preview",lambda *args:None)
    await api.post("ops/run",json=[])
    failed=(await api.get("ops")).json()["schedule"]
    assert "실패" in failed["result"] and failed["last"]==result["last"]
    data=(await api.get("ops/export")).json()
    check=(await api.post("ops/import",json=data)).json()
    assert (await api.post("ops/import",json={**data,"confirm":check["confirm"]})).is_success
    r=(await api.get("reviews")).json()[0]
    assert (await api.post("reviews/export",json=[{"id":r["id"],"version":0}])).content.startswith(b"PK")


async def test_policy_validation_is_non_mutating(api):
    old=(await api.get("policies")).json()
    data={**old[0],"name":"가상 재검증"}
    key=data.pop("id")
    assert (await api.post(f"policies/validate?key={key}",json=data)).is_success
    assert (await api.get("policies")).json()==old
    data["aql"]="잘못된 조회"
    assert (await api.put(f"policies/{key}",json=data)).status_code==422
    assert (await api.get("policies")).json()==old


async def test_excel_safe_limits():
    from app.api.v1.templates import excel_rows, safe_cell, workbook_bytes
    from fastapi import HTTPException
    from types import SimpleNamespace
    from io import BytesIO
    from openpyxl import load_workbook
    values=["00042",123456789012345678,None," =1+1","***",0]
    columns=[{"variable":f"log.f{i}","label":str(i),"format":fmt}
             for i,fmt in enumerate(("number","number","auto","auto","number","kst"))]
    t=SimpleNamespace(columns=columns,options={})
    row=SimpleNamespace(offense_id=1,payload={f"f{i}":v for i,v in enumerate(values)})
    rows=excel_rows(t,[row],{},row.payload.keys())
    data=workbook_bytes(t,rows,"sample.xlsx")[1]
    with BytesIO(data) as stream:
        assert list(load_workbook(stream).active.values)[1]==("00042",str(values[1]),None,"' =1+1","***","1970-01-01 09:00:00")
    with pytest.raises(HTTPException):
        safe_cell("가"*32768)


async def test_environment_binding_and_scope(application,api):
    operations.recover(application)
    from app.seed import seed
    from app.models import Control
    with Session(application.state.engine) as db:
        db.get(Control,"deployment").data={"environment":"validation"}
        db.flush()
        with pytest.raises(RuntimeError,match="합성 자료"):
            seed(db)
    application.state.environment="production"
    with pytest.raises(RuntimeError,match="기존 DB"):
        operations.recover(application)


async def test_separate_systems(api):
    await api.post("offenses/collect?extended=true")
    rows=(await api.get("reviews")).json()
    group=[next(r for r in rows if r["offenses"]==[i]) for i in (8001,8004)]
    assert group[0]["user_id"]==group[1]["user_id"] and group[0]["service"]!=group[1]["service"]
    assert (await api.post("reviews/decide",json={"action":"merge",
        "targets":[{"id":r["id"],"version":0} for r in group]})).status_code==409
