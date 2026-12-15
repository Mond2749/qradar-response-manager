import pytest
from sqlalchemy.orm import Session

from app.models import LogRow
from sqlalchemy import select

pytestmark = pytest.mark.anyio


async def setup(api):
    await api.post("offenses/collect?extended=true")
    return (await api.get("reviews")).json()


def target(row):
    return {"id": row["id"], "version": row["version"]}


async def decide(api, action, *rows, reason=""):
    return await api.post("reviews/decide", json={"targets": list(map(target, rows)), "action": action, "reason": reason})


async def test_review_people(api):
    rows = await setup(api)
    c = next(r for r in rows if r["user_id"] == "demo-c")
    profile = (await api.get(f"reviews/{c['id']}")).json()["profile"]
    assert not profile["email"]
    employee = {"user_id":"new-demo", "user_name":"가상", "department":"가상팀", "position":"팀원",
                "email":"new@example.invalid"}
    result = await api.post("employees", json=employee)
    assert result.status_code == 201
    assert (await api.post("employees", json=employee)).status_code == 409
    assert (await api.put("employees/"+str(result.json()["id"]), json={**employee,"position":"팀장"})).is_success
    assert "position" not in (await api.get("employees")).json()[-1]
    assert (await api.put(f"reviews/{c['id']}/profile", json={**profile,"version":0,"department":"수동"})).is_success
    assert (await decide(api, "request", c)).status_code == 409
    detail = (await api.get(f"reviews/{c['id']}")).json()
    assert detail["profile"]["department"] == "수동"
    assert (await decide(api, "request", detail)).is_success


async def test_group_and_exclude(api):
    rows = await setup(api)
    a = next(r for r in rows if r["offenses"] == [8001])
    other = next(r for r in rows if r["offenses"] == [8002])
    b = next(r for r in rows if r["offenses"] == [8006] and r["policy"] == a["policy"])
    assert (await decide(api, "merge", a, other)).status_code == 409
    assert (await decide(api, "merge", a, a)).status_code == 409
    assert (await decide(api, "merge", a, b)).is_success
    assert (await api.get(f"reviews/{b['id']}")).status_code == 409
    merged = (await api.get(f"reviews/{a['id']}")).json()
    assert merged["offenses"] == [8001,8006]
    assert (await decide(api, "exclude", merged, other)).status_code == 422
    assert (await decide(api, "exclude", merged, other, reason="합성 제외")).is_success
    assert len((await api.get("subjects/history")).json()) == 3


async def test_review_rejects_wrong_user(api, engine):
    rows = await setup(api)
    a,b = [next(r for r in rows if r["offenses"] == [7001] and r["user_id"] == uid)
           for uid in ["demo-a", "demo-b"]]
    assert (await decide(api,"merge",a,b)).status_code == 409
    with Session(engine) as db, db.begin():
        row = db.scalar(select(LogRow).where(LogRow.subject_id == a["id"]))
        row.payload = {**row.payload,"user_id":"demo-b"}
    assert (await api.get(f"reviews/{a['id']}")).status_code == 409
    assert (await decide(api, "request", b, a)).status_code == 409
    assert (await api.get(f"reviews/{b['id']}")).json()["stage"] == "검토 대기"


async def test_composition_isolated_history_and_workbook(api, engine):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.aql import WINDOW
    config = (await api.get("policies")).json()[0]
    pid = config.pop("id")
    config.update(summary_aql="SELECT user_id, COUNT(*) AS n FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id " + WINDOW,
                  summary_fields=["user_id","n"])
    assert (await api.put(f"policies/{pid}", json=config)).is_success
    rows = await setup(api)
    a,b = [next(r for r in rows if r["offenses"] == [7001] and r["user_id"] == uid)
           for uid in ["demo-a", "demo-b"]]
    mail = {"name":"가상 공통", "subject_template":"공통", "body_template":"<p>{{department}} · {{log.marker}}</p>"}
    assert (await api.post("templates/mail", json=mail)).is_success
    policy = {**mail,"name":"정책별", "policy_id":pid,"subject_template":"{{user_name}} v1"}
    created = (await api.post("templates/mail", json=policy)).json()
    options = {"filename":"검토자료.xlsx","sheet":"상세","header":True,"filter":True}
    excel = {"name":"가상 엑셀","policy_id":pid,"options":options,"columns":[
        {"label":"시각","variable":"detected_at","format":"kst","width":32},
        {"label":"표식","variable":"log.marker"},{"label":"직급","variable":"position"}]}
    assert (await api.post("templates/excel", json=excel)).status_code == 422
    excel["columns"][-1] = {"label":"부서", "variable":"department"}
    assert (await api.post("templates/excel", json=excel)).is_success
    assert "marker" in (await api.get("templates/raw-fields/available")).json()
    assert (await decide(api,"request",a,b)).is_success
    path = f"reviews/{a['id']}"
    assert (await api.put(path+"/profile", json={"user_name":"가상 수정","department":"=1+1<가상>","position":"=1+1",
                                               "email":"test@example.invalid","version":1})).is_success
    response = await api.get(path+"/materials")
    assert response.is_success, response.text
    m = response.json()
    assert m["subject"] == "가상 수정 v1" and "&lt;가상&gt;" in m["html"]
    assert m["summary"] == [{"Offense":7001,"user_id":"demo-a","n":2}]
    assert "B-01" not in repr(m)
    other = (await api.get(f"reviews/{b['id']}/materials")).json()
    assert "A-01" not in repr(other) and "가상 수정" not in repr(other)
    assert (await api.put("templates/mail/"+str(created["id"]), json={**policy,"subject_template":"변경"})).is_success
    assert (await api.get(path+"/materials")).json()["subject"] == m["subject"]
    draft = {"subject":"{{department}} 요청", "body":"<p>{{user_name}} {{deadline}}</p>",
             "recipient":"review@example.invalid","cc":"cc@example.invalid","deadline":"2026-12-18","version":2}
    for bad in [{"body":'<img src="https://example.invalid">'},{"body":"<script>x</script>"},{"cc":"bad"}]:
        assert (await api.put(path+"/draft", json={**draft,**bad})).status_code == 422
    assert (await api.put(path+"/draft",json=draft)).is_success
    assert (await api.put(path+"/draft",json=draft)).status_code == 409
    assert (await api.get(path+"/excel?version=2")).status_code == 409
    file = await api.get(path+"/excel?version=3")
    assert file.is_success and "filename*" in file.headers["content-disposition"]
    sheet = load_workbook(BytesIO(file.content))["상세"]
    assert sheet.auto_filter.ref == "A1:C3" and sheet.column_dimensions["A"].width == 32
    assert sheet["C2"].value == "'=1+1<가상>" and sheet["C2"].data_type == "s"
    assert sheet["A2"].value == m["excel"]["rows"][0][0]
    assert [sheet["B2"].value, sheet["B3"].value] == ["A-01", "A-02"]
    assert (await api.post(path+"/apply?version=3")).is_success
    applied = (await api.get(path+"/materials")).json()
    assert applied["subject"] == "변경" and applied["body"] != draft["body"]
    assert all(applied[k] == draft[k] for k in ("recipient","cc","deadline"))
    assert "v2" in (await api.get(path)).json()["history"][-1]["action"]
    with Session(engine) as db, db.begin():
        row = db.scalar(select(LogRow).where(LogRow.subject_id == a["id"]))
        row.payload = {**row.payload,"offense_id":1234}
    assert (await api.get(path+"/excel?version=4")).status_code == 409
    assert (await api.get(path+"/materials")).status_code == 409


async def test_multi_offense_mail(api):
    rows = await setup(api)
    a = next(r for r in rows if r["offenses"] == [8001])
    b = next(r for r in rows if r["offenses"] == [8006] and r["policy"] == a["policy"])
    assert (await decide(api,"merge",a,b)).is_success
    merged = (await api.get(f"reviews/{a['id']}")).json()
    assert (await decide(api,"request",merged)).is_success
    result = (await api.get(f"reviews/{a['id']}/materials")).json()
    assert [item["id"] for item in merged["detections"]] == [8001,8006]
    assert sum(row["탐지건수"] for row in result["summary"]) == 2
    assert result["excel"]["count"] == 2
    assert (await api.get(f"reviews/{b['id']}/materials")).status_code == 409


async def test_early_completion_records_history_without_dispatch(api,engine):
    from app.models import Subject, ProgressHistory, Dispatch
    rows=await setup(api)
    chosen=[r for r in rows if r["offenses"]==[7001]][:2]
    assert len(chosen)==2
    data={"targets":[target(r) for r in chosen],"action":"complete","result":"내부 검토","reason":"증빙 확인"}
    for field in ["result","reason"]:
        assert (await api.post("reviews/decide",json={**data,field:"   "})).status_code==422
    assert (await api.post("reviews/decide",json={**data,"targets":[target(chosen[0]),dict(target(chosen[1]),version=99)]})).status_code==409
    assert (await api.post("reviews/decide",json=data)).is_success
    assert (await api.post("reviews/decide",json=data)).status_code==409
    for r in chosen:
        detail=(await api.get(f"reviews/{r['id']}")).json()
        assert detail["stage"]=="소명 완료" and detail["result"]=="내부 검토" and detail["completed"]
        assert not detail["sent"] and not detail["replied"] and not detail["dispatches"]
        assert "증빙 확인" in detail["history"][-1]["action"]
        with Session(engine) as db:
            row=db.get(Subject,r["id"])
            assert row.completed_at and not row.requested_at and row.progress=="소명 완료"
            assert db.scalar(select(ProgressHistory).where(ProgressHistory.subject_id==r["id"])).review_comment=="증빙 확인"
            assert not db.scalar(select(Dispatch.id).where(Dispatch.subject_id==r["id"]))
    key=chosen[0]["id"]
    assert (await api.post(f"reviews/{key}/transition",json={"version":1,"action":"재처리","reason":"추가 검토"})).is_success
    assert (await api.get(f"reviews/{key}")).json()["stage"]=="검토 대기"


async def test_builtin_reports_are_available_and_frozen(api,engine):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.models import Subject
    rows=await setup(api)
    chosen=next(r for r in rows if r["offenses"]==[7001] and r["user_id"]=="demo-a")
    key=chosen["id"]
    assert "탐지 대상 정보" in (await api.get("templates/defaults/mail")).json()["preview"]
    assert (await api.get("templates/defaults/excel")).json()["options"]["filter"]
    assert (await decide(api,"request",chosen)).is_success
    with Session(engine) as db:
        snapshots=db.get(Subject,key).review["templates"]
        assert snapshots["mail"]["version"]==snapshots["excel"]["version"]==1
        assert snapshots["excel"]["id"]==0 and {"policy"} == {c["variable"] for c in snapshots["excel"]["columns"]}
    assert (await api.post("templates/mail",json={"name":"추가 양식","subject_template":"새 양식","body_template":"<p>확인</p>"})).is_success
    info=(await api.get(f"reviews/{key}/materials")).json()
    assert info["subject"]==snapshots["mail"]["subject_template"] and "탐지 요약" in info["html"]
    assert info["recipient"]=="" and info["cc"]==""
    workbook=load_workbook(BytesIO((await api.get(f"reviews/{key}/excel?version=1")).content))
    sheet=workbook.active
    assert sheet.title=="상세 내역" and sheet.auto_filter.ref
    cells=list(sheet.values)
    assert list(cells[0])==info["excel"]["headers"] and len(cells)==3
    assert cells == [("탐지정책",), (chosen["policy"],), (chosen["policy"],)]
    assert "B-01" not in str(cells)
    assert (await api.post("reviews/decide",json={"action":"complete","targets":[{"id":key,"version":1}],
                                                "reason":"변경 불가","result":"확인"})).status_code==409
