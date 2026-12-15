import os
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app import smtp
from app.aql import WINDOW
from app.summary import split_summary

pytestmark = pytest.mark.anyio

SERVER = {"host":"127.0.0.1", "port":11025, "tests":["test@example.invalid"], "enabled":True, "tls":"none"}


async def prepare(api):
    assert not (await api.get("mail/settings")).json()["enabled"]
    assert (await api.put("mail/settings", json=SERVER)).is_success
    assert (await api.put("mail/sender", json={"email":"robot@example.invalid"})).is_success
    config = (await api.get("policies")).json()[0]
    pid = config.pop("id")
    config.update(summary_aql="SELECT user_id, DISTINCTCOUNT(marker) AS unique_n, SUM(logsourceid) AS total, "
                  "MIN(marker) AS first_value, MAX(marker) AS last_value FROM events WHERE INOFFENSE({{offense_id}}) "
                  "GROUP BY user_id " + WINDOW)
    assert (await api.put(f"policies/{pid}", json=config)).is_success
    assert (await api.post("templates/excel", json={"name":"격리 검증용", "columns":[
        {"label":"marker","variable":"log.marker"}, {"label":"rule_id","variable":"log.rule_id"}]})).is_success
    await api.post("offenses/collect?extended=true")
    rows = (await api.get("reviews")).json()
    a,b = [next(r for r in rows if r["offenses"] == [7001] and r["user_id"] == uid) for uid in ("demo-a","demo-b")]
    key = a["id"]
    target = {"id":key, "version":0}
    assert (await api.post("reviews/decide", json={"action":"request","targets":[target]})).is_success
    path = f"reviews/{key}"
    result = (await api.get(path+"/materials")).json()
    assert result["summary"][0]["unique_n"] == 2 and result["summary"][0]["last_value"] == "A-02"
    assert "B-01" not in str(result)
    assert result["recipient"] == ""
    bad = {"version":1, "subject":"가상", "body":"<p>{{log.marker}}</p>", "recipient":"other@example.invalid"}
    assert (await api.put(path+"/draft", json=bad)).is_success
    async def approve():
        m = (await api.get(path+"/materials")).json()
        return await api.post(f"mail/{key}/approve", json={k:m[k] for k in ("version","fingerprint")})
    assert (await approve()).status_code == 409
    assert (await api.put(path+"/draft", json={**bad,"version":2,"recipient":"a@example.invalid","cc":"cc@example.invalid"})).is_success
    response = await approve()
    assert response.is_success, response.text
    assert (await api.post(f"mail/{key}/cancel",json={"version":4})).is_success
    assert (await api.post(f"mail/{key}/send",json={"version":4})).status_code == 409
    assert (await approve()).is_success
    return key, b["id"]


@pytest.mark.parametrize("state", ["수락","부분 수락","결과 불명확","실패"])
async def test_delivery(api, monkeypatch, state):
    key, other = await prepare(api)
    calls = []
    def deliver(cfg, mail, content):
        calls.append(content)
        return {"state":state}
    monkeypatch.setattr(smtp, "deliver", deliver)
    path = f"mail/{key}/send"
    result = await api.post(path, json={"version":6})
    assert result.json()["state"] == state
    assert (await api.post(path, json={"version":6})).status_code == 409
    assert len(calls) == 1
    detail = (await api.get(f"reviews/{key}")).json()
    dispatch = detail["dispatches"][0]["id"]
    assert (await api.get(f"mail/{other}/archive/{dispatch}")).status_code == 404
    assert (await api.get(f"mail/{key}/archive/{dispatch}")).content == calls[0]
    cells = str(list(load_workbook(BytesIO(calls[0])).active.values))
    assert "B-01" not in cells and "A-01" in cells
    assert (detail["stage"] == "소명 진행") == (state in ("수락","부분 수락"))


@pytest.mark.skipif(os.getenv("QRM_TEST_MAILPIT") != "1", reason="로컬 Mailpit 전용")
async def test_mailpit(api, engine):
    from email.parser import BytesParser
    from email.policy import default
    import httpx
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.models import Dispatch

    key, _ = await prepare(api)
    with Session(engine) as db:
        approved = db.scalars(select(Dispatch).filter_by(subject_id=key, state="승인")).one()
        body = approved.snapshot["mail"]["html"].encode()
        attachment = approved.attachment
        dispatch = approved.id
    assert (await api.post("mail/connect", json={})).json()["state"] == "연결 성공"
    assert (await api.post("mail/test", json={"email":"test@example.invalid"})).json()["state"] == "수락"
    assert (await api.post(f"mail/{key}/send", json={"version":6})).json()["state"] == "수락"
    assert (await api.post(f"mail/{key}/send", json={"version":6})).status_code == 409
    with Session(engine) as db:
        saved = db.get(Dispatch, dispatch)
        message_id = saved.result["message_id"].strip("<>")
        assert saved.attachment == attachment and saved.state == "수락"
    port = int(os.getenv("QRM_TEST_MAILPIT_HTTP_PORT", "18025"))
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False) as inbox:
        listing = (await inbox.get("messages")).json()["messages"]
        found, = [m for m in listing if m["MessageID"].strip("<>") == message_id]
        raw = (await inbox.get(f"message/{found['ID']}/raw")).content
    msg = BytesParser(policy=default).parsebytes(raw)
    assert str(msg["To"]) == "a@example.invalid" and str(msg["Cc"]) == "cc@example.invalid"
    assert msg.get_body(("html",)).get_payload(decode=True) == body
    file, = msg.iter_attachments()
    assert file.get_payload(decode=True) == attachment
    assert (await api.get(f"mail/{key}/archive/{dispatch}")).content == attachment
    cells = str(list(load_workbook(BytesIO(file.get_payload(decode=True))).active.values))
    assert "A-01" in cells and "A-02" in cells and "B-01" not in cells


async def test_lifecycle(api, monkeypatch):
    from datetime import datetime
    from app.api.v1.progress import KST
    key, _ = await prepare(api)
    monkeypatch.setattr(smtp, "deliver", lambda *args: {"state":"수락"})
    path = f"reviews/{key}"

    async def change(action, **fields):
        row = (await api.get(path)).json()
        return await api.post(path+"/transition", json={"action":action,"version":row["version"], **fields})

    assert (await change("소명 완료")).status_code == 409
    assert (await api.post(f"mail/{key}/send", json={"version":6})).is_success
    assert (await change("회신 완료", replied="2000-01-01", response="가상")).status_code == 422
    assert (await change("회신 완료", replied=str(datetime.now(KST).date()), response="합성 회신")).is_success
    assert (await change("소명 완료", result="종결", comment="검토함")).is_success
    detail = (await api.get(path)).json()
    assert detail["completed"] and detail["sent"] and detail["replied"] and detail["response"] == "합성 회신"
    assert (await change("재처리", reason="재검토")).is_success
    assert (await change("제외", reason="재검토")).status_code == 409
    row = (await api.get(path)).json()
    assert row["stage"] == "검토 대기" and "합성 회신" in str(row["history"])
    assert row["dispatches"][0]["state"] == "수락"


async def test_dynamic_returned_rows():
    class Client:
        async def query_logs(self, **kwargs):
            return SimpleNamespace(state="complete", rows=[
                {"uid":"a","custom_score":21}, {"uid":"b","custom_score":12}, {"custom_score":999},
                {"uid":"a","policy_id":999}, {"uid":"a","offense_id":999}])
    config = {"id":7, "sources":[5], "minutes":15, "user_id_field":"uid",
              "summary_aql":"SELECT uid, MAX(score) AS custom_score FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY uid "+WINDOW}
    values = await split_summary(Client(), config, {"id":1, "start_time":"2026-01-01T00:00:00Z"}, [{"uid":"a"},{"uid":"b"}])
    assert values == {"a":[{"uid":"a","custom_score":21}], "b":[{"uid":"b","custom_score":12}]}


async def test_same_user_multiple_policies(api):
    assert (await api.post("templates/excel", json={"name":"격리 검증용", "columns":[
        {"label":"marker","variable":"log.marker"}, {"label":"rule_id","variable":"log.rule_id"}]})).is_success
    await api.post("offenses/collect?extended=true")
    rows = [r for r in (await api.get("reviews")).json() if r["offenses"] == [8006]]
    assert len(rows) == 2 and rows[0]["user_id"] == rows[1]["user_id"] and rows[0]["policy"] != rows[1]["policy"]
    targets = [{"id":r["id"],"version":0} for r in rows]
    assert (await api.post("reviews/decide", json={"action":"merge","targets":targets})).status_code == 409
    assert (await api.post("reviews/decide", json={"action":"request","targets":targets})).is_success
    rules = []
    for row in rows:
        path = f"reviews/{row['id']}"
        materials = (await api.get(path+"/materials")).json()
        assert row["policy"] in materials["html"]
        workbook = load_workbook(BytesIO((await api.get(path+"/excel?version=1")).content))
        headers, values = list(workbook.active.values)
        rules.append(values[headers.index("rule_id")])
    assert set(rules) == {4101,4102}


@pytest.mark.parametrize("outcome", ["부분", "중단", "거절", "시간초과"])
async def test_transport(monkeypatch, outcome):
    class Relay:
        def ehlo_or_helo_if_needed(self): pass
        def close(self): pass
        def mail(self, sender): return 250, b""
        def rcpt(self, value): return (550 if outcome == "거절" or value.startswith("cc") else 250), b""
        def data(self, content):
            if outcome == "시간초과":
                raise TimeoutError
            if outcome == "중단":
                raise OSError
            assert outcome != "거절"
            return 250, b""
    monkeypatch.setattr(smtp.smtplib, "SMTP", lambda *args, **kwargs:Relay())
    result = smtp.deliver(smtp.Settings(**SERVER,sender="robot@example.invalid"),
                          {"recipient":"a@example.invalid","cc":"cc@example.invalid","subject":"합성","html":"합성"})
    assert result["state"] == {"부분":"부분 수락","중단":"결과 불명확","거절":"실패","시간초과":"결과 불명확"}[outcome]


async def test_change_and_reapprove(api, monkeypatch):
    key, _ = await prepare(api)
    sent = []
    def deliver(*args):
        sent.append(args)
        return {"state":"수락"}
    monkeypatch.setattr(smtp, "deliver", deliver)
    path = f"mail/{key}/"
    body = {"version":6}
    assert (await api.put("mail/sender", json={"email":"second@example.invalid"})).is_success
    assert (await api.post(path+"send",json=body)).status_code == 409
    assert not sent
    assert (await api.post(path+"cancel",json=body)).is_success
    assert (await api.put(f"reviews/{key}/draft",json={"version":7,"recipient":"a@example.invalid",
                                                     "subject":"수정","body":"다시 확인"})).is_success
    m = (await api.get(f"reviews/{key}/materials")).json()
    assert (await api.post(path+"approve",json={"version":8,"fingerprint":m["fingerprint"]})).is_success
    assert (await api.post(path+"send",json={"version":9})).is_success
    assert len(sent) == 1 and sent[0][1]["subject"] == "수정"
    assert (await api.post(f"reviews/{key}/transition",json={"version":11,"action":"추가 소명","reason":"확인"})).is_success
    assert (await api.get(f"reviews/{key}")).json()["stage"] == "메일 작성"


async def test_disabled(api):
    assert (await api.post("mail/test",json={"email":"test@example.invalid"})).status_code == 422
    assert (await api.put("mail/settings",json={**SERVER,"enabled":False})).is_success
    assert (await api.post("mail/test",json={"email":"test@example.invalid"})).status_code == 409
    assert (await api.put("mail/settings",json={**SERVER,"username":"demo","password":"synthetic"})).status_code == 422
    assert "password" not in (await api.get("mail/settings")).json()


async def test_interrupted_send_recovers_without_resending(api,application,engine,monkeypatch):
    from app.api.v1.operations import recover
    from app.api.v1.mail import claim
    from app.api.v1.reviews import record
    from sqlalchemy.orm import Session
    key,_=await prepare(api)
    with Session(engine) as db, db.begin():
        root,*_=claim(db,key,6,"전송 확인 필요")
        record(root,"SMTP 전송 시작",stage="전송 확인 필요")
    monkeypatch.setattr(smtp,"deliver",lambda *args: pytest.fail("자동 재전송"))
    recover(application)
    recover(application)
    info=(await api.get(f"reviews/{key}")).json()
    assert info["dispatches"][0]["state"]=="결과 불명확" and info["version"]==8
    assert (await api.post(f"mail/{key}/send",json={"version":6})).status_code==409
    assert (await api.post(f"mail/{key}/resolve",json={"version":8,"reason":"합성 미수락 확인"})).is_success


async def test_original_bytes_evidence_and_new_round(api,monkeypatch):
    from datetime import datetime
    from app.api.v1.progress import KST
    key,other=await prepare(api)
    path=f"reviews/{key}"
    item=(await api.get(path)).json()["dispatches"][0]
    attachment=(await api.get(f"mail/{key}/archive/{item['id']}")).content
    captured=[]
    monkeypatch.setattr(smtp,"deliver",lambda cfg,mail,body:captured.append((mail,body)) or {"state":"수락"})
    assert (await api.post(f"mail/{key}/send",json={"version":6})).is_success
    assert captured==[(item["mail"],attachment)]
    row=(await api.get(path)).json()
    data=dict(version=row["version"],action="회신 완료",replied=str(datetime.now(KST).date()),
              response="가상",evidence_text="합성 증빙\n")
    monkeypatch.delenv("QRM_REPLY_EVIDENCE",raising=False)
    assert (await api.post(path+"/transition",json=data)).status_code==403
    monkeypatch.setenv("QRM_REPLY_EVIDENCE","1")
    assert (await api.post(path+"/transition",json=data)).is_success
    assert (await api.get(path+"/evidence/1")).content==data["evidence_text"].encode()
    assert (await api.get(f"reviews/{other}/evidence/1")).status_code==404
    row=(await api.get(path)).json()
    assert (await api.post(path+"/transition",json=dict(action="추가 소명",version=row["version"],reason="추가 확인"))).is_success
    m=(await api.get(path+"/materials")).json()
    assert (await api.post(f"mail/{key}/approve",json={k:m[k] for k in ("version","fingerprint")})).is_success
    history=(await api.get(path)).json()["dispatches"]
    assert history[0]["round"]==2 and history[1]==item|{"state":"수락","result":row["dispatches"][0]["result"]}


async def test_changed_attachment_and_partial_raw_blocked(api,engine,monkeypatch):
    from app.models import Dispatch,LogRow
    from sqlalchemy.orm import Session
    from sqlalchemy import select
    key,other=await prepare(api)
    monkeypatch.setattr(smtp,"deliver",lambda *args: pytest.fail("혼입된 자료 전송"))
    with Session(engine) as db,db.begin():
        mail=db.scalar(select(Dispatch).filter_by(subject_id=key,state="승인"))
        original=mail.attachment
        mail.attachment=b"other-case"
    assert (await api.post(f"mail/{key}/send",json={"version":6})).status_code==409
    with Session(engine) as db,db.begin():
        db.scalar(select(Dispatch).filter_by(subject_id=key,state="승인")).attachment=original
        db.delete(db.scalar(select(LogRow).filter_by(subject_id=key)))
    assert (await api.post(f"mail/{key}/send",json={"version":6})).status_code==409


async def test_smtp_mime_exact_bytes(monkeypatch):
    from email.parser import BytesParser
    from email.policy import default
    class Relay:
        def ehlo_or_helo_if_needed(self): pass
        def mail(self,address): return 250,b""
        def rcpt(self,address): return 250,b""
        def close(self): pass
        def data(self,data):
            message=BytesParser(policy=default).parsebytes(data)
            assert message.get_body().get_payload(decode=True)=="<p>합성</p>".encode()
            assert next(message.iter_attachments()).get_payload(decode=True)==b"exact"
            return 250,b""
    monkeypatch.setattr(smtp.smtplib,"SMTP",lambda *args,**kwargs:Relay())
    result=smtp.deliver(smtp.Settings(**SERVER,sender="robot@example.invalid"),dict(
        recipient="a@example.invalid",cc="",subject="합성",html="<p>합성</p>",filename="test.xlsx"),b"exact")
    assert result["state"]=="수락"


async def test_new_subject_and_new_offenses_never_join_draft_or_history(api,monkeypatch):
    from app.qradar import mock
    from datetime import datetime
    from app.api.v1.progress import KST
    key,_=await prepare(api)
    path=f"reviews/{key}"
    assert (await api.post(f"mail/{key}/cancel",json={"version":6})).is_success
    draft=(await api.get(path+"/materials")).json()
    params={"rule_id":3101,"source_id":1}
    async def detect(n):
        assert (await api.post("offenses/scenario",json={**params,"offense_id":n})).is_success
        return next(r for r in (await api.get("reviews")).json() if r["offenses"]==[n])
    assert (await detect(9101))["stage"]=="검토 대기"
    assert (await api.get(path+"/materials")).json()==draft
    assert (await api.post(f"mail/{key}/approve",json={k:draft[k] for k in ("version","fingerprint")})).is_success
    assert (await detect(9102))["stage"]=="검토 대기"
    monkeypatch.setattr(smtp,"deliver",lambda *args:{"state":"수락"})
    assert (await api.post(f"mail/{key}/send",json={"version":8})).is_success
    for step in [dict(action="회신 완료",response="가상",replied=str(datetime.now(KST).date())),
                 dict(action="소명 완료",result="가상",comment="가상")]:
        row=(await api.get(path)).json()
        assert (await api.post(path+"/transition",json={**step,"version":row["version"]})).is_success
    previous=(await api.get(path)).json()
    assert (await detect(9103))["user_id"]=="demo-a"
    demo=mock.demo_row
    monkeypatch.setattr(mock,"demo_row",lambda actor,index=1:demo("NEW",index))
    new=await detect(9104)
    assert new["user_id"]=="demo-new" and new["policy"]==previous["policy"]
    assert (await api.get(path)).json()==previous
    assert (await api.post("offenses/7001/classification",json={"confirmed":True,"policy_id":1,"reason":"가상 확인"})).status_code==409


async def test_missing_mail_variable_rejects_approval(api):
    key,_=await prepare(api)
    assert (await api.post(f"mail/{key}/cancel",json={"version":6})).is_success
    path=f"reviews/{key}"
    assert (await api.put(path+"/draft",json={"version":7,"recipient":"a@example.invalid",
                                             "subject":"기한 {{deadline}}","body":"가상"})).is_success
    m=(await api.get(path+"/materials")).json()
    assert "deadline" in m["missing"]
    assert (await api.post(f"mail/{key}/approve",json={"version":8,"fingerprint":m["fingerprint"]})).status_code==422
