"""Isolated tests; no external network and no Windows runtime execution."""
import unittest
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, event as sqla_event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.aql import render, bounded_query, QueryError
from app.classification import normalize, classify
from app.catalog import PolicyInput, save_policy
from app.qradar.live import validate_page, RemoteError, LiveQRadarClient
from app.qradar.options import Options
from app.qradar.base import QueryResult
from app.models import Base, LogSource, Service, Policy, ExceptionCondition, Rule, Control
from app.main import create_app
from app.core.config import Settings
from app.api.v1.settings import full_catalog
from app.access import failures

AQL = "SELECT * FROM events WHERE INOFFENSE({{offense_id}})"
EVENT = {"id":12,"description":"고객 과다 조회","start_time":1760000000000,"last_updated_time":1760000300000,
         "last_persisted_time":1760000100000,"offense_source":"user-a",
         "logsource_ids":[21,99],"rules":[{"id":31},{"id":32}]}
CONFIG = PolicyInput(name="조회",service_id=1,aql=AQL,user_id_field="user_id",user_name_field="user_name").model_dump()
CONFIG["id"] = 1


def database():
    engine = create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    @sqla_event.listens_for(engine,"connect")
    def fk(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    return engine


class RangeTests(unittest.TestCase):
    def test_valid_range(self):
        self.assertEqual(validate_page("items 0-9/13",206,0,10,10),13)
        self.assertEqual(validate_page("items = 10 - 12 / 13",206,10,10,3),13)
        self.assertEqual(validate_page("items */0",206,0,10,0),0)
    def test_missing_header_only_complete_count(self):
        self.assertEqual(validate_page("",206,0,10,3,3,ariel=True),3)
        for args in [(206,0,10,3,4),(206,10,10,3,13),(200,0,10,3,None)]:
            with self.assertRaises(RemoteError):validate_page("",*args,ariel=True)
    def test_malformed_partial(self):
        for header,n,expected in [("garbage",3,3),("items 0-3/3",3,3),("items 1-3/3",3,3),
                                   ("items 0-2/4",3,4),("items 0-2/3",3,4)]:
            with self.assertRaises(RemoteError):validate_page(header,206,0,10,n,expected,ariel=True)


class AQLTests(unittest.TestCase):
    def test_auto_window_order_and_scope(self):
        e = normalize(EVENT)
        q, ids, _, start, end = render({**CONFIG,"aql":AQL+" ORDER BY devicetime DESC"},e,[21],"logs")
        self.assertTrue(start <= datetime.fromisoformat(e["start_time"]) < end)
        self.assertIn("Z'",q)
        self.assertIn("AND logsourceid IN (21) ORDER BY devicetime DESC LIMIT 11 START", bounded_query(q,ids,11))
    def test_wrong_scope_or_syntax(self):
        e=normalize(EVENT)
        for q in ["SELECT * FROM events WHERE logsourceid=21","SELECT * FROM events WHERE INOFFENSE(99)",
                  AQL+" OR 1=1", AQL+" START '2020-01-01' STOP '2020-02-01'", AQL+"; DELETE FROM events"]:
            with self.assertRaises(QueryError):render({**CONFIG,"aql":q},e,[21],"logs")
    def test_offense_user(self):
        e=normalize(EVENT)
        q,_,uid,*_=render({**CONFIG,"identity_mode":"field","query_mode":"user",
                            "aql":AQL+" AND user_id = '{{user_id}}'"},e,[21],"logs")
        self.assertEqual(uid,"user-a")
        self.assertIn("user_id = 'user-a'",q)
    def test_long_span(self):
        with self.assertRaises(QueryError):
            render({**CONFIG,"minutes":1},normalize(EVENT),[21],"logs")
    def test_summary(self):
        q,ids,*_=render({**CONFIG,"summary_aql":"SELECT user_id, COUNT(*) AS cnt FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id"},normalize(EVENT),[21],"summary")
        self.assertIn("AND logsourceid IN (21) GROUP BY user_id LIMIT 11",bounded_query(q,ids,11))


class ClassificationTests(unittest.TestCase):
    def test_explicit_exclusion_and_conflict(self):
        engine=database()
        with Session(engine) as db:
            db.add_all([Service(id=1,name="업무"),Service(id=2,name="다른 서비스")]);db.flush()
            db.add(LogSource(id=21,name="업무로그",action="조회",service_id=1));db.flush()
            policy=Policy()
            save_policy(db,policy,PolicyInput(name="고객조회",service_id=1,source_ids=[21],
                                              description_keywords=["과다 조회"],aql=AQL))
            e=normalize(EVENT,allow_mock_default=False)
            self.assertEqual(classify(db,e).state,"미분류")
            db.add(ExceptionCondition(source_id=99,reason="관리자가 확인한 기본 소스",active=True));db.flush()
            result=classify(db,e)
            self.assertEqual(result.state,"분류 완료")
            self.assertEqual(result.plans[0]["sources"],[21])
            self.assertIn([None,21],result.plans[0]["pairs"])
            self.assertEqual(e["source_ids"],[21,99])
            # Unknown, other-service or malformed sources are not silently ignored.
            db.add(LogSource(id=22,name="다른 로그",action="조회",service_id=2));db.flush()
            self.assertEqual(classify(db,{**e,"source_ids":[21,22,99]}).state,"검토 필요")
            self.assertEqual(classify(db,{**e,"incomplete_sources":True}).state,"검토 필요")
    def test_missing_sources(self):
        event=normalize({**EVENT,"logsource_ids":None})
        self.assertTrue(event["incomplete_sources"])


class LiveTests(unittest.TestCase):
    def run_search(self, count, header, expected_ok=True, sample=False):
        calls=[]
        def handler(req):
            calls.append((req.method,req.url.path))
            if req.method=="POST" and req.url.path=="/api/ariel/searches":
                self.assertIn("LIMIT 11",req.url.params["query_expression"])
                return httpx.Response(201,json={"search_id":"abc123"})
            if req.method=="GET" and req.url.path.endswith("/abc123"):
                return httpx.Response(200,json={"status":"COMPLETED","record_count":count})
            if req.method=="GET" and req.url.path.endswith("/results"):
                self.assertEqual(req.headers["Range"],"items=0-9")
                return httpx.Response(206,json={"events":[{"logsourceid":21} for _ in range(min(count,10))]},
                                      headers={"Content-Range":header} if header else {})
            if req.method=="DELETE":
                return httpx.Response(204)
            raise AssertionError(req.url.path)
        options=Options(mode="real",base_url="https://example.invalid",version="27.0",token="fake")
        client=LiveQRadarClient(options,transport=httpx.MockTransport(handler))
        e=normalize(EVENT)
        q,*_=render(CONFIG,e,[21],"logs")
        coro=client.query_logs(event_id="12",aql=q,plan=CONFIG,event=e,source_ids=[21],diagnostic_sample=sample)
        if expected_ok:
            result=asyncio.run(coro)
            self.assertEqual(result.state,"partial" if sample and count>10 else "complete")
            self.assertEqual(result.total,count)
        else:
            with self.assertRaises(RemoteError):asyncio.run(coro)
        self.assertIn(("DELETE","/api/ariel/searches/abc123"),calls)
    def test_real_complete_headerless(self):self.run_search(3,"")
    def test_real_partial_bad(self):self.run_search(3,"items 0-3/3",False)
    def test_real_limit(self):self.run_search(11,"items 0-9/11",False)
    def test_diagnostic_sample(self):self.run_search(11,"items 0-9/11",True,True)


class SyncTests(unittest.TestCase):
    def test_all_pages_and_duplicates(self):
        class Client:
            async def list_sources(self, offset):
                return QueryResult(tuple({"id":i,"name":str(i)} for i in range(offset+1,min(offset+2,3)+1)),total=3)
        self.assertEqual(asyncio.run(full_catalog(Client(),"sources",2)),{1:"1",2:"2",3:"3"})
        class Broken:
            async def list_sources(self, offset):
                return QueryResult(({"id":1,"name":"x"},),total=2)
        with self.assertRaises(RemoteError):asyncio.run(full_catalog(Broken(),"sources",1))



class CollectTests(unittest.TestCase):
    def collect_one(self, wrong=False, multi=False, headerless=False, custom=False, source=21, raw_rule=None, raw_offense=None, user_condition=False, missing_name=False):
        from app.collection import collect
        from app.models import Subject, Offense, LogRow, Roster
        engine=database()
        calls=[]
        def handler(req):
            calls.append(req.method)
            if req.method=="POST" and req.url.path=="/api/ariel/searches":
                return httpx.Response(201,json={"search_id":"test-search"})
            if req.method=="GET" and req.url.path.endswith("/test-search"):
                return httpx.Response(200,json={"status":"COMPLETED","record_count":12 if multi else 1})
            if req.method=="GET" and req.url.path.endswith("/results"):
                ranged="Range" in req.headers
                start=int(req.headers["Range"].split("=")[1].split("-")[0]) if ranged else 0
                total=12 if multi else 1
                stop=min(start+10,total) if ranged else total
                return httpx.Response(206 if ranged else 200,json={"events":[({"logsourceid":source,"devicetime":1760000010000+i,
                    "EMP_NO": "user-b" if wrong else " user-a ",
                    "EMP_NAME":None if missing_name else "Test Person",
                    "user_id":"other-login", "user_name":"Other Alias", "offense_id":raw_offense,
                    "rule_id":raw_rule} if custom else {"logsourceid":source,"devicetime":1760000010000+i,
                    "user_id":"user-b" if wrong else "user-a","user_name":"Test Person"}) for i in range(start,stop)]},
                    headers={} if headerless or not ranged else {"Content-Range":f"items {start}-{stop-1}/{total}"})
            if req.method=="DELETE":return httpx.Response(204)
            raise AssertionError(req.url.path)
        options=Options(mode="real",base_url="https://example.invalid",version="27.0",token="fake")
        client=LiveQRadarClient(options,transport=httpx.MockTransport(handler))
        with Session(engine) as db:
            db.add(Service(id=1,name="업무"));db.flush()
            db.add_all([LogSource(id=21,name="업무로그",action="조회",service_id=1),
                        ExceptionCondition(source_id=99,reason="기본 소스",active=True)]);db.flush()
            save_policy(db,Policy(),PolicyInput(name="고객조회",service_id=1,source_ids=[21],
                description_keywords=["과다 조회"],aql=AQL+(" AND \"EMP_NO\" = '{{user_id}}'" if user_condition else ""),identity_mode="field",
                user_id_field="EMP_NO" if custom else "user_id", user_name_field="EMP_NAME" if custom else "user_name"))
            event={**EVENT,"offense_source":' "user-a" '} if custom else EVENT
            asyncio.run(collect(db,client,extended=True,key=12,selected_events=[event]))
            db.commit()
            offense=db.get(Offense,12)
            if wrong or (custom and str(source).strip() != "21") or raw_offense is not None and str(raw_offense) != "12" or missing_name:
                self.assertNotEqual(offense.status,"수집 완료")
                if custom:
                    expected = ("USER_MISMATCH" if wrong else "SOURCE_MISMATCH" if str(source).strip() != "21" else
                                "OFFENSE_MISMATCH" if raw_offense is not None and str(raw_offense) != "12" else "EMP_NAME")
                    self.assertIn(expected, offense.reason)
                self.assertEqual(len(db.scalars(select(Subject)).all()),0)
                return
            self.assertEqual(offense.status,"수집 완료",offense.reason)
            subject=db.scalars(select(Subject)).one()
            self.assertEqual(subject.user_id,"user-a")
            self.assertIsNone(subject.email)
            self.assertEqual(subject.status,"미매핑")
            self.assertIsNotNone(db.get(Roster,subject.roster_id))
            self.assertEqual(len(db.scalars(select(LogRow)).all()),12 if multi else 1)
            if custom:
                from app.api.v1.templates import subject_data
                from app.api.v1.detections import subject_detail
                row=db.scalars(select(LogRow)).first()
                self.assertEqual(row.payload["user_id"],"other-login")
                self.assertEqual(row.payload["EMP_NO"]," user-a ")
                self.assertEqual(row.payload["rule_id"],raw_rule)
                self.assertEqual(row.payload["_qrm_verified_scope"]["logsourceid"],21)
                self.assertEqual(row.payload["_qrm_verified_scope"]["user_id"],"user-a")
                self.assertNotIn("_qrm_verified_scope",subject_data(db,subject.id,review=True)[-1])
                detail=subject_detail(12,subject.id,db)
                self.assertNotIn("_qrm_verified_scope",detail["logs"][0])
            before=len(calls)
            result=asyncio.run(collect(db,client,extended=True,selected_events=[event]))
            self.assertEqual(result["skipped"],1)
            self.assertEqual(before,len(calls))
    def test_collect_real_empty_roster_and_duplicate(self):self.collect_one()
    def test_cross_user_rejected(self):self.collect_one(True)
    def test_production_multi_page(self):self.collect_one(multi=True)
    def test_headerless_full_verified_refetch(self):self.collect_one(multi=True,headerless=True)
    def test_custom_id_alias_offense_only(self):self.collect_one(custom=True,source=" 21 ",raw_rule=999)
    def test_custom_id_alias_user_condition(self):self.collect_one(custom=True,raw_offense="12",user_condition=True)
    def test_custom_wrong_user(self):self.collect_one(custom=True,wrong=True)
    def test_custom_wrong_source(self):self.collect_one(custom=True,source=99)
    def test_custom_wrong_offense(self):self.collect_one(custom=True,raw_offense=100)
    def test_custom_missing_name(self):self.collect_one(custom=True,missing_name=True)
    def test_strict_rule_and_missing_source(self):
        from app.aql import real_row, checked_id
        e=normalize(EVENT,allow_mock_default=False)
        plan={**CONFIG,"user_id_field":"EMP_NO","pairs":[[31,21]],"rule_ids":[31]}
        row={"logsourceid":21,"EMP_NO":"user-a","rule_id":999,"devicetime":1760000000000}
        with self.assertRaisesRegex(QueryError,"RULE_MISMATCH"):
            real_row(row,plan,e,[21],[31],"logs","user-a",1,False)
        with self.assertRaisesRegex(QueryError,"SOURCE_MISSING"):
            real_row({**row,"logsourceid":None},plan,e,[21],[31],"logs","user-a",1,False)
        self.assertEqual(checked_id(' "user-a" '),"user-a")
        with self.assertRaises(QueryError):checked_id("user a")

class PolicyScopeTests(unittest.TestCase):
    QUERY = """SELECT logsourceid, starttime, devicetime, "EMP_NO", "NAME", qid FROM events WHERE logsourceid IN ({{logsource_ids}}) AND "EMP_NO" = '{{user_id}}' AND qid = 12345 ORDER BY devicetime DESC"""

    def config(self):
        return {**CONFIG,"query_mode":"policy_user","identity_mode":"field","offense_field":"offense_source",
                "user_id_field":"EMP_NO","user_name_field":"NAME","aql":self.QUERY,"source_ids":[21],
                "rules":[31,32],"minutes":60}

    def test_render_policy_and_evidence_same_window(self):
        e=normalize(EVENT,allow_mock_default=False)
        plan=self.config()
        query,ids,uid,start,end=render(plan,e,[21],"logs")
        proof,_,_,start2,end2=render(plan,e,[21],"evidence")
        self.assertNotIn("INOFFENSE",query)
        self.assertIn("INOFFENSE(12)",proof)
        self.assertEqual((start,end),(start2,end2))
        self.assertEqual(uid,"user-a")
        self.assertIn("AND logsourceid IN (21)",bounded_query(query,ids,501))
        legacy={**plan,"query_mode":"user","aql":"""SELECT * FROM events WHERE "EMP_NO" = '{{user_id}}' START '{{start_time}}' STOP '{{end_time}}'"""}
        self.assertIn("INOFFENSE(12)",render(legacy,e,[21],"logs")[0])

    def test_unsafe_or_unbounded_rejected(self):
        e=normalize(EVENT,allow_mock_default=False)
        for q in [self.QUERY.replace(" AND qid = 12345",""),
                  self.QUERY.replace(""" AND "EMP_NO" = '{{user_id}}'""",""),
                  self.QUERY.replace("qid = 12345","qid = 12345 OR 1=1"),
                  self.QUERY.replace("qid = 12345","qid = 12345; DELETE FROM events"),
                  self.QUERY.replace("qid = 12345","INOFFENSE({{offense_id}})"),
                  self.QUERY.replace("qid = 12345","eventcount = 1"),
                  self.QUERY.replace("SELECT ","SELECT DISTINCT ",1)]:
            with self.subTest(q=q), self.assertRaises(QueryError):
                render({**self.config(),"aql":q},e,[21],"logs")
        with self.assertRaises(QueryError):
            render({**self.config(),"rules":[31]},e,[21],"logs")
        with self.assertRaises(QueryError):
            render({**self.config(),"source_ids":[]},e,[21],"logs")

    def test_dedicated_source_guard(self):
        e=normalize(EVENT,allow_mock_default=False)
        q=self.QUERY.replace(" AND qid = 12345","")
        cfg={**self.config(),"aql":q,"aggregation":{"dedicated_source_ids":[21]}}
        self.assertNotIn("INOFFENSE",render(cfg,e,[21],"logs")[0])
        self.assertIn("INOFFENSE(12)",render(cfg,e,[21],"evidence")[0])
        for bad in ([99],[21,99],[],["21"],[21,21]):
            with self.subTest(bad=bad),self.assertRaises(QueryError):
                render({**cfg,"aggregation":{"dedicated_source_ids":bad}},e,[21],"logs")
        with self.assertRaises(QueryError):
            render({**cfg,"source_ids":[21,99]},e,[21],"logs")
        with self.assertRaises(QueryError):
            render({**cfg,"aql":q.replace("logsourceid IN ({{logsource_ids}}) AND ","")},e,[21],"logs")
        with self.assertRaises(QueryError):
            render({**cfg,"aql":q.replace(""" AND "EMP_NO" = '{{user_id}}'""","")},e,[21],"logs")

    def test_hf9_batch(self):
        from app.aql import real_row
        cfg={**self.config(),"minutes":1800,"aggregation":{"period_mode":"day_kst","business_days_back":1,"late_minutes":360}}
        event=normalize(EVENT)
        q,ids,uid,start,end=render(cfg,event,[21],"logs")
        self.assertEqual(end-start,timedelta(hours=30))
        self.assertIn("devicetime < "+str(int((start+timedelta(days=1)).timestamp()*1000)),q)
        raw={"EMP_NO":uid,"NAME":"Test Person","logsourceid":21,"qid":12345,
             "devicetime":int((start+timedelta(hours=23)).timestamp()*1000),
             "starttime":int((start+timedelta(hours=26)).timestamp()*1000)}
        def check(row):
            return real_row(row,cfg,event,ids,[31,32],"logs",uid,1,False,start,end)
        self.assertTrue(check(raw))
        with self.assertRaises(QueryError):check({**raw,"devicetime":raw["starttime"]})
        with self.assertRaises(QueryError):check({**raw,"starttime":int(end.timestamp()*1000)})
        with self.assertRaises(QueryError):render({**cfg,"minutes":1440},event,[21],"logs")

    def test_hf9_directory(self):
        self.collect_case(daily=True,hook=self.exercise_directory)

    def exercise_directory(self,db,subject,offense):
        from types import SimpleNamespace as NS
        from app import smtp
        from app.api.v1 import mail, reviews
        from app.materials import bindings
        from app.models import Employee,Dispatch
        from fastapi import HTTPException
        address="test@example.invalid"
        db.add(Employee(roster_id=subject.roster_id,user_id=subject.user_id,user_name=subject.user_name,email=address))
        db.flush()
        reviews.Directory(db).apply(subject)
        _,inputs,profile=reviews.checked(db,subject,reviews.Directory(db))
        request=NS(state=NS(role="admin"),app=NS(state=NS(smtp=smtp.Settings(host="localhost",enabled=True,sender="from@example.invalid"))))
        for target in ("another@example.invalid",address):
            subject.review={"stage":"메일 작성","version":1,"templates":bindings(db,subject,inputs),
                            "draft":{"recipient":target,"subject":"소명","body":"확인"}}
            result,_,_=mail.preview(request,subject,inputs,profile)
            data=mail.Approval(version=1,fingerprint=result["fingerprint"])
            if target!=address:
                with self.assertRaises(HTTPException):mail.approve(subject.id,data,request,db)
            else:
                mail.approve(subject.id,data,request,db)
                self.assertIsNone(db.scalars(select(Dispatch)).one().snapshot["mail"]["manual_verification"])

    def test_hf9_approval(self):
        self.collect_case(daily=True,hook=self.exercise_mail)

    def exercise_mail(self,db,subject,offense):
        from types import SimpleNamespace as NS
        from threading import Lock
        from app import smtp
        from app.api.v1 import mail, reviews
        from app.materials import bindings
        from app.models import Dispatch,Offense,Subject
        from fastapi import HTTPException
        import io,openpyxl
        cfg=smtp.Settings(host="localhost",port=1025,tls="none",enabled=True,sender="sender@example.invalid")
        request=NS(state=NS(role="admin",name="tester"),app=NS(state=NS(smtp=cfg,rc_guard=Lock())))
        _,inputs,profile=reviews.checked(db,subject,reviews.Directory(db))
        subject.review={"stage":"메일 작성","version":1,"templates":bindings(db,subject,inputs),
                        "draft":{"recipient":"user@example.invalid","subject":"소명","body":"확인","cc":"copy@example.invalid"}}
        db.commit()
        result,excel,rows=mail.preview(request,subject,inputs,profile)
        self.assertEqual(result["excel"]["headers"],["발생일시"])
        self.assertEqual(len(rows),33)
        data=mail.Approval(version=1,fingerprint=result["fingerprint"])
        with self.assertRaises(HTTPException) as err:mail.approve(subject.id,data,request,db)
        self.assertIn("확인 근거",err.exception.detail)
        data.manual_reason="사내 주소록 대조 완료"
        request.state.role="operator"
        with self.assertRaises(HTTPException):mail.approve(subject.id,data,request,db)
        request.state.role="admin"
        version=mail.approve(subject.id,data,request,db)["version"]
        db.commit()
        item=db.scalars(select(Dispatch)).one()
        self.assertEqual(openpyxl.load_workbook(io.BytesIO(item.attachment)).active.max_row,34)
        self.assertTrue(item.snapshot["mail"]["message_id"])
        with patch("smtplib.SMTP") as mock:
            conn=mock.return_value
            conn.mail.return_value=(250,b"ok")
            conn.rcpt.return_value=(250,b"ok")
            conn.data.return_value=(250,b"ok")
            self.assertEqual(mail.send(subject.id,mail.Version(version=version),request,db)["stage"],"소명 진행")
            db.commit()
            self.assertEqual(item.result["message_id"],item.snapshot["mail"]["message_id"])
            with self.assertRaises(HTTPException):mail.send(subject.id,mail.Version(version=version),request,db)
            conn.data.assert_called_once()
        duplicate=NS(id=987,policy_id=subject.policy_id,user_id=subject.user_id,config=subject.config)
        with self.assertRaises(HTTPException):mail.check_duplicates(db,duplicate,[(duplicate,offense)])
        duplicate.user_id="another"
        mail.check_duplicates(db,duplicate,[(duplicate,offense)])

    def collect_case(self, bad=None, compare=False, daily=False, materials=False, dedicated=False, refresh=False,hook=None, additional=()):
        from app.collection import collect
        from app.models import Subject, Offense, LogRow, Execution
        from app.api.v1.templates import subject_data
        from app.materials import summary_rows
        calls={}
        def row(i):
            return {"logsourceid":21,"EMP_NO":"user-a","NAME":"Test Person","qid":12345,
                    "ACTION":"다운로드","DEPT":"정보보호팀",
                    "starttime":1760000000000+i, "devicetime":1760000000000+i}
        all_rows=[row(i) for i in range(33)]
        proof=all_rows[19:]
        if bad=="user":all_rows[0]={**all_rows[0],"EMP_NO":"another"}
        if bad=="source":all_rows[0]={**all_rows[0],"logsourceid":99}
        if bad=="filter":all_rows[0]={**all_rows[0],"qid":22222}
        if bad=="time":all_rows[0]={**all_rows[0],"starttime":1760100000000}
        if bad=="device_day":all_rows[0]={**all_rows[0],"devicetime":1760100000000}
        if bad=="proof_missing":all_rows[19]={**all_rows[19],"devicetime":1760000000900}
        if bad=="no_evidence":proof=[]
        current = EVENT
        def handler(req):
            path=req.url.path
            if req.method=="POST":
                query=req.url.params["query_expression"]
                k="evidence" if f"INOFFENSE({current['id']})" in query else "policy"
                if daily:
                    if not dedicated:
                        self.assertIn(""""ACTION" = '다운로드'""",query)
                    else:
                        self.assertNotIn('"ACTION" =',query)
                    self.assertNotIn("qid =",query)
                    self.assertIn("AND devicetime >=",query)
                    self.assertIn("AND devicetime <",query)
                else:
                    self.assertIn("qid = 12345",query)
                self.assertIn("logsourceid IN (21)",query)
                self.assertIn(f"""\"EMP_NO" = '{current["offense_source"]}'""",query)
                calls[k]=query
                return httpx.Response(201,json={"search_id":k})
            k=path.split("/")[-2] if path.endswith("/results") else path.split("/")[-1]
            rows=proof if k=="evidence" else all_rows
            if current["offense_source"] != EVENT["offense_source"]:
                rows=[{**r, "EMP_NO":current["offense_source"], "NAME":"Person B", "DEPT":"가상부서B"} for r in rows]
            if req.method=="DELETE":return httpx.Response(204)
            if path.endswith("/results"):
                offset=int(req.headers["Range"].split("=")[1].split("-")[0])
                limit=int(req.headers["Range"].split("-")[-1])-offset+1
                result=rows[offset:offset+limit]
                header={"Content-Range": f"items {offset}-{offset+len(result)-1}/{len(rows)}" if result else f"items */{len(rows)}"}
                return httpx.Response(206,json={"events":result},headers=header)
            return httpx.Response(200,json={"status":"COMPLETED","record_count":len(rows)})
        client=LiveQRadarClient(Options(mode="real",base_url="https://example.invalid",version="27.0",token="fake",max_minutes=1440 if daily else 60),transport=httpx.MockTransport(handler))
        with Session(database()) as db:
            db.add(Service(id=1,name="업무"));db.flush()
            db.add_all([LogSource(id=21,name="업무로그",action="조회",service_id=1),
                        ExceptionCondition(source_id=99,reason="기본 소스",active=True)]);db.flush()
            data=PolicyInput(name="고객조회",service_id=1,source_ids=[21],description_keywords=["과다 조회"],
                             query_mode="policy_user",aql=self.QUERY.replace(" AND qid = 12345","") if dedicated else self.QUERY.replace("qid = 12345", """"ACTION" = '다운로드'""") if daily else self.QUERY,identity_mode="field",
                             user_id_field="EMP_NO",user_name_field="NAME",
                             field_mapping={"department":"DEPT"},
                             aggregation={"period_mode":"day_kst",**({"dedicated_source_ids":[21]} if dedicated else {})} if daily else {})
            save_policy(db,Policy(),data)
            asyncio.run(collect(db,client,extended=True,key=12,selected_events=[EVENT]))
            db.commit()
            offense=db.get(Offense,12)
            if bad:
                self.assertNotEqual(offense.status,"수집 완료",offense.reason)
                self.assertEqual(len(db.scalars(select(Subject)).all()),0)
                return
            self.assertEqual(offense.status,"수집 완료",offense.reason)
            subject=db.scalars(select(Subject)).one()
            self.assertEqual(subject.config["scope_stats"]["offense_count"],14)
            self.assertEqual(subject.config["scope_stats"]["policy_count"],33)
            self.assertEqual(subject.config["raw_count"],33)
            self.assertEqual(calls["evidence"].split(" START ")[1],calls["policy"].split(" START ")[1])
            _,_,_,logs,_,fields=subject_data(db,subject.id,review=True)
            self.assertEqual(len(logs),33)
            self.assertNotIn("_qrm_verified_scope",fields)
            self.assertNotIn("offense_id",logs[0].payload)
            self.assertEqual(sum(v["탐지건수"] for v in summary_rows(subject,offense,logs)),33)
            self.assertEqual({e.stage:e.count for e in db.scalars(select(Execution))},{"evidence":14,"logs":33})
            from app.api.v1.rc2 import local_offense
            self.assertEqual(local_offense(12,db)["scope_comparison"][0]["policy_count"],33)
            if daily:
                from app.aql import day_bounds
                start,end=day_bounds(datetime.fromisoformat(offense.event["start_time"]))
                self.assertEqual(subject.config["scope_stats"]["start"],start.isoformat())
                self.assertEqual(subject.config["scope_stats"]["end"],end.isoformat())
                self.assertEqual((end-start).total_seconds(),86400)
                from app.api.v1.detections import offense_detail
                from fastapi import Response
                detail=offense_detail(offense.id,db,Response())
                self.assertEqual(detail["detected_count"],33)
                self.assertEqual(detail["scope_comparison"][0]["offense_count"],14)
            for current in additional:
                asyncio.run(collect(db,client,extended=True,key=current["id"],selected_events=[current]))
                db.commit()
                self.assertEqual(db.get(Offense,current["id"]).status,"수집 완료")
            if hook:hook(db,subject,offense)
            if materials:
                from app.api.v1.rc2 import save_excel_policy, PolicyExcelSettings, get_excel_policy
                from app.api.v1.reviews import checked, save_excel_settings, ExcelSettings, edit_profile, Profile
                from app.api.v1.templates import TemplateColumn, workbook_bytes
                from app.materials import bindings, build
                from app.roster import Directory
                from fastapi import HTTPException
                import openpyxl, io
                columns=[TemplateColumn(label="발생일시",variable="log.devicetime",format="kst"),
                         TemplateColumn(label="사번",variable="log.EMP_NO",format="text"),
                         TemplateColumn(label="부서명",variable="log.DEPT")]
                preset=get_excel_policy(subject.policy_id,db)
                saved=save_excel_policy(subject.policy_id,PolicyExcelSettings(template_id=preset["template_id"],version=preset["version"],columns=columns),db)
                self.assertEqual(saved["version"],1)
                group,inputs,profile=checked(db,subject,Directory(db))
                self.assertEqual(profile["department"],"정보보호팀")
                subject.review={"version":1,"stage":"메일 작성","templates":bindings(db,subject,inputs),"draft":{"subject":"검토","body":"확인","recipient":""}}
                report,excel,output=build(subject,inputs,profile)
                self.assertEqual(report["detected_count"],33)
                self.assertIn("정보보호팀",report["html"])
                self.assertEqual(report["excel"]["headers"],["발생일시","사번","부서명"])
                self.assertEqual(len(output),33)
                self.assertEqual(sum(r["탐지건수"] for r in report["summary"]),33)
                edit_profile(subject.id,Profile(version=1,user_name="Test Person",department="수동 부서",position="",email=""),db)
                group,inputs,profile=checked(db,subject,Directory(db))
                self.assertEqual(profile["department"],"수동 부서")
                revised=save_excel_settings(subject.id,ExcelSettings(version=2,columns=[columns[1],columns[0]]),db)
                self.assertEqual(revised["version"],3)
                report,excel,output=build(subject,inputs,profile)
                self.assertEqual(report["excel"]["headers"],["사번","발생일시"])
                self.assertEqual(len(output),33)
                result=workbook_bytes(excel,output,"test.xlsx")
                content=result[1] if isinstance(result,tuple) else result
                book=openpyxl.load_workbook(io.BytesIO(content))
                self.assertEqual(book.active.max_row,34)
                self.assertEqual(book.active["A2"].value,"user-a")
                self.assertEqual(book.active["B2"].value[:10],report["summary"][0]["탐지일"])
                from app.api.v1.reviews import batch_excel, batch_transition, BulkTransition
                from app.api.v1.progress import Target
                from types import SimpleNamespace
                import zipfile
                request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
                zip_result=batch_excel([Target(id=subject.id,version=3)],request,db)
                with zipfile.ZipFile(io.BytesIO(zip_result.body)) as archive:
                    self.assertEqual(archive.namelist(),[f"review-{subject.id}.xlsx"])
                    detail_excel=openpyxl.load_workbook(io.BytesIO(archive.read(archive.namelist()[0])))
                    self.assertEqual(detail_excel.active.max_row,34)
                with self.assertRaises(HTTPException):
                    batch_transition(BulkTransition(targets=[Target(id=subject.id,version=2)],action="제외",reason="stale"),db)
                self.assertEqual(subject.review["stage"],"메일 작성")

                self.assertEqual(get_excel_policy(subject.policy_id,db)["columns"][0]["label"],"발생일시")
                with self.assertRaises(HTTPException):
                    save_excel_settings(subject.id,ExcelSettings(version=2,columns=columns),db)
                with self.assertRaises(HTTPException):
                    save_excel_settings(subject.id,ExcelSettings(version=3,columns=[TemplateColumn(label="invalid",variable="log.not_returned")]),db)
                subject.review={**subject.review,"stage":"발송 대기"}
                with self.assertRaises(HTTPException):
                    save_excel_settings(subject.id,ExcelSettings(version=3,columns=columns),db)
            if compare:
                from app.api.v1.rc2 import compare_preview, compare_confirm, CompareRequest, Confirmation
                from app.materials import build
                from types import SimpleNamespace
                from threading import Lock
                from fastapi import HTTPException
                state=SimpleNamespace(connection=client.options, test_transport=client.transport,
                    aql_preview_lock=Lock(), ariel_lock=Lock(), rc2_previews={})
                request=SimpleNamespace(app=SimpleNamespace(state=state),state=SimpleNamespace(name="test"))
                previous_count=len(db.scalars(select(Execution)).all())
                preview=compare_preview(CompareRequest(offense_id=12),request,db)
                confirm=Confirmation(preview_id=preview["preview_id"],confirmed=True)
                actual=compare_confirm(confirm,request,db)
                self.assertEqual((actual["offense_count"],actual["policy_count"]),(14,33))
                self.assertNotIn("user-a",str(actual))
                self.assertEqual(len(db.scalars(select(Execution)).all()),previous_count)
                with self.assertRaises(HTTPException):
                    compare_confirm(confirm,request,db)
                subject.review={"version":1,"draft":{"subject":"검토","body":"확인","recipient":""}}
                item=subject_data(db,subject.id,review=True)
                report,excel,output=build(subject,[item],{"user_name":"Test Person","department":"","position":""})
                self.assertEqual(len(output),33)
                self.assertEqual(sum(r["탐지건수"] for r in report["summary"]),33)
                self.assertEqual(set(report["summary"][0]),{"탐지일","탐지정책","탐지건수"})
            if refresh:
                from app.api.v1.rc2 import draft_refresh_preview, draft_refresh_confirm, CompareRequest, Confirmation
                from app.api.v1.reviews import checked
                from app.models import Dispatch
                from app.materials import bindings, build
                from app.roster import Directory
                from types import SimpleNamespace
                from threading import Lock
                from fastapi import HTTPException
                # Simulate a completed legacy 14-row offense with a saved unsent draft.
                for row in logs[:19]:
                    db.delete(row)
                db.flush()
                subject.config={**subject.config,"raw_count":14,
                    "scope_stats":{**subject.config["scope_stats"],"policy_count":14}}
                group,inputs,profile=checked(db,subject,Directory(db))
                draft={"subject":"보존 제목","body":"<p>보존 본문</p>","recipient":"test@example.invalid","cc":"copy@example.invalid","deadline":""}
                subject.review={"version":1,"stage":"메일 작성","templates":bindings(db,subject,inputs),
                                "draft":draft,"profile":{"department":"수동 부서"}}
                db.commit()
                state=SimpleNamespace(connection=client.options,test_transport=client.transport,
                    aql_preview_lock=Lock(),ariel_lock=Lock(),rc2_previews={})
                request=SimpleNamespace(app=SimpleNamespace(state=state),state=SimpleNamespace(name="test"))
                def rows():
                    return db.scalars(select(LogRow).filter_by(offense_id=12).order_by(LogRow.sequence)).all()
                def preview():
                    return draft_refresh_preview(CompareRequest(offense_id=12),request,db)
                def confirm(p):
                    return draft_refresh_confirm(Confirmation(preview_id=p["preview_id"],confirmed=True),request,db)
                self.assertEqual(len(rows()),14)
                p=preview()
                self.assertEqual(p["old_count"],14)
                subject.review={**subject.review,"version":2}
                with self.assertRaises(HTTPException):
                    confirm(p)
                self.assertEqual(len(rows()),14)
                p=preview()
                before=all_rows[0]
                all_rows[0]={**before,"EMP_NO":"other-user"}
                with self.assertRaises(HTTPException):
                    confirm(p)
                all_rows[0]=before
                self.assertEqual(len(rows()),14)
                p=preview()
                got=confirm(p)
                db.commit()
                self.assertEqual((got["old_count"],got["offense_count"],got["policy_count"]),(14,14,33))
                self.assertEqual(len(rows()),33)
                self.assertEqual(subject.review["draft"],draft)
                self.assertEqual(subject.review["profile"]["department"],"수동 부서")
                self.assertEqual(subject.review["version"],3)
                self.assertEqual(subject.review["raw_refreshes"][-1]["before"]["count"],14)
                self.assertEqual(subject.review["raw_refreshes"][-1]["after"]["count"],33)
                self.assertIn("14건 → 33건",subject.review["history"][-1]["action"])
                group,inputs,profile=checked(db,subject,Directory(db))
                report,excel,output=build(subject,inputs,profile)
                self.assertEqual(report["detected_count"],33)
                self.assertEqual(len(output),33)
                self.assertEqual(sum(v["탐지건수"] for v in report["summary"]),33)
                with self.assertRaises(HTTPException):confirm(p)
                # Any approval history, including cancelled, blocks refresh.
                db.add(Dispatch(subject_id=subject.id,version=3,state="취소",snapshot={},attachment=b"",result={}))
                db.flush()
                with self.assertRaises(HTTPException):preview()
            result=asyncio.run(collect(db,client,extended=True,selected_events=[EVENT]))
            self.assertEqual(result["skipped"],1)

    def test_refresh_existing_draft_14_to_33(self):self.collect_case(refresh=True)
    def test_daily_policy_33_count_materials(self):self.collect_case(daily=True,materials=True)
    def test_dedicated_daily_33(self):self.collect_case(daily=True,dedicated=True)
    def test_dedicated_wrong_source(self):self.collect_case(daily=True,dedicated=True,bad="source")
    def test_dedicated_wrong_user(self):self.collect_case(daily=True,dedicated=True,bad="user")
    def test_daily_device_time_outside_rejected(self):self.collect_case(daily=True,bad="device_day")
    def test_department_conflict_not_guessed(self):
        from app.api.v1.templates import raw_department
        from types import SimpleNamespace
        subject=SimpleNamespace(config={"field_mapping":{"department":"DEPT"}})
        inputs=[(subject,[SimpleNamespace(payload={"DEPT":"부서A"}),SimpleNamespace(payload={"DEPT":"부서B"})])]
        self.assertEqual(raw_department(inputs),{"fields":["DEPT"],"candidates":["부서A","부서B"],"conflict":True})
    def test_case_excel_access(self):
        from app.access import authorized
        self.assertFalse(authorized("operator","rc2/excel-policy/1",True))
        self.assertTrue(authorized("operator","reviews/1/excel-settings",True))
        self.assertFalse(authorized("viewer","reviews/1/excel-settings",False))
    def test_day_boundaries(self):
        from app.aql import day_bounds
        kst=timezone(timedelta(hours=9))
        before=datetime(2026,12,15,23,59,59,tzinfo=kst)
        after=datetime(2026,12,16,0,0,0,tzinfo=kst)
        start,end=day_bounds(before)
        self.assertEqual(start.isoformat(),"2026-12-14T15:00:00+00:00")
        self.assertEqual(end,day_bounds(after)[0])
        e=normalize(EVENT,allow_mock_default=False)
        cfg={**self.config(),"minutes":1440,"aggregation":{"period_mode":"day_kst"}}
        _,_,_,start,end=render(cfg,e,[21],"logs")
        with self.assertRaises(QueryError):render(cfg,e,[21],"logs",start=start+timedelta(minutes=1),end=end)
    def test_policy_compare_completed_read_only(self):self.collect_case(compare=True)
    def test_policy_33_evidence_14(self):self.collect_case()
    def test_policy_wrong_user(self):self.collect_case("user")
    def test_policy_wrong_source(self):self.collect_case("source")
    def test_policy_wrong_filter(self):self.collect_case("filter")
    def test_policy_wrong_time(self):self.collect_case("time")
    def test_policy_proof_missing(self):self.collect_case("proof_missing")
    def test_policy_no_evidence(self):self.collect_case("no_evidence")


class APITests(unittest.TestCase):
    def setUp(self):
        self.app=create_app(Settings(_env_file=None, qradar_mode="mock"))
        self.app.state.engine=database()
        self.app.state.fixture=True
        self.client=TestClient(self.app,headers={"X-QRM":"1"})
    def test_page_and_security(self):
        # React 화면은 Playwright에서 확인하고 여기서는 연결 API를 검사한다.
        self.assertIn("/api/v1/rc2/aql/preview", self.app.openapi()["paths"])
        r=self.client.get("/api/v1/rc2/security")
        self.assertEqual(r.status_code,200,r.text)
        r=self.client.put("/api/v1/rc2/security",json={"min_password_length":14,"require_complexity":True,"idle_minutes":10,"absolute_minutes":60})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get("/api/v1/rc2/security").json()["min_password_length"],14)
    def test_aql_approval_single_use(self):
        r=self.client.post("/api/v1/rc2/aql/preview",json={"offense_id":8001,"aql":"SELECT * FROM events WHERE INOFFENSE(8001)"})
        self.assertEqual(r.status_code,200,r.text)
        key=r.json()["preview_id"]
        r=self.client.post("/api/v1/rc2/aql/confirm",json={"preview_id":key,"confirmed":True})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"완료",r.text)
        self.assertEqual(self.client.post("/api/v1/rc2/aql/confirm",json={"preview_id":key,"confirmed":True}).status_code,409)
    def test_policy_user_daily_validate_save_update_api(self):
        with Session(self.app.state.engine) as db:
            db.add(Service(id=1,name="업무"));db.flush()
            db.add(LogSource(id=21,name="업무로그",action="다운로드",service_id=1))
            db.commit()
        payload=PolicyInput(name="다운로드",service_id=1,source_ids=[21],identity_mode="field",
                            offense_field="offense_source",user_id_field="EMP_NO",user_name_field="NAME",
                            query_mode="policy_user",minutes=1440,
                            aggregation={"period_mode":"day_kst"},
                            aql=PolicyScopeTests.QUERY.replace("qid = 12345","ACTION = 'download'")).model_dump()
        root="/api/v1/policies"
        r=self.client.post(root+"/validate",json=payload)
        self.assertEqual(r.status_code,200,r.text)
        r=self.client.post(root,json=payload)
        self.assertEqual(r.status_code,201,r.text)
        key=r.json()["id"]
        r=self.client.post(root+"/validate?key="+str(key),json=payload)
        self.assertEqual(r.status_code,200,r.text)
        r=self.client.put(root+"/"+str(key),json=payload)
        self.assertEqual(r.status_code,200,r.text)
        saved=self.client.get(root).json()[0]
        self.assertEqual(saved["aggregation"]["period_mode"],"day_kst")
        self.assertEqual(saved["query_mode"],"policy_user")
        self.assertEqual(saved["minutes"],1440)
        batch={**payload,"aggregation":{"period_mode":"day_kst","business_days_back":1,"late_minutes":360}}
        r=self.client.put(root+"/"+str(key),json=batch)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get(root).json()[0]["minutes"],1800)
        batch["aggregation"]["late_minutes"]=1441
        self.assertEqual(self.client.post(root+"/validate",json=batch).status_code,422)
        invalid={**payload,"aql":payload["aql"].replace(" AND ACTION = 'download'","")}
        self.assertEqual(self.client.post(root+"/validate",json=invalid).status_code,422)
        dedicated={**invalid,"aggregation":{"period_mode":"day_kst","dedicated_source_ids":[21]}}
        r=self.client.put(root+"/"+str(key),json=dedicated)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get(root).json()[0]["aggregation"]["dedicated_source_ids"],[21])
        wrong={**dedicated,"aggregation":{"period_mode":"day_kst","dedicated_source_ids":[99]}}
        self.assertEqual(self.client.put(root+"/"+str(key),json=wrong).status_code,422)

    def test_delete_unused_source(self):
        with Session(self.app.state.engine) as db:
            db.add(LogSource(id=55,name="테스트",action="조회"));db.commit()
        self.assertEqual(self.client.delete("/api/v1/log-sources/55").status_code,200)
        with Session(self.app.state.engine) as db:self.assertIsNone(db.get(LogSource,55))
    def test_no_admin(self):
        self.app.state.fixture=False
        self.assertEqual(self.client.get("/api/v1/rc2/security").status_code,401)
        self.assertEqual(self.client.post("/api/v1/rc2/aql/preview",json={"offense_id":8001}).status_code,401)
    def test_session_login_policy(self):
        from app.access import add, Credentials
        with Session(self.app.state.engine) as db:
            add(db,Credentials(name="tester",password="example-password-1"),"admin")
            db.commit()
        self.app.state.fixture=False
        r=self.client.post("/api/v1/access/login",json={"name":"tester","password":"example-password-1"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get("/api/v1/rc2/security").status_code,200)
        self.assertEqual(self.client.post("/api/v1/access/logout").status_code,200)
        self.assertEqual(self.client.get("/api/v1/rc2/security").status_code,401)


class Hotfix7Tests(unittest.TestCase):
    def test_default_daily_summary_policy_and_kst(self):
        from app.materials import summaries_for
        from types import SimpleNamespace as NS
        a = NS(config={"name":"고객 다운로드 과다"}, policy_id=1)
        b = NS(config={"name":"고객조회 과다"}, policy_id=2)
        offense = NS(id=1)
        day = datetime(2026,12,14,tzinfo=timezone(timedelta(hours=9)))
        stamp = int(day.timestamp()*1000)
        rows = [NS(payload={"devicetime":str(stamp),"starttime":stamp+86400000}) for _ in range(33)]
        later = NS(payload={"devicetime":stamp+86400000})
        missing = NS(payload={})
        results = summaries_for([(a,offense,None,rows,{},None),
                                 (a,offense,None,[later,missing],{},None),
                                 (b,offense,None,[rows[0]],{},None)])
        self.assertEqual(results, [
            {"탐지일":"2026-12-14","탐지정책":"고객 다운로드 과다","탐지건수":33},
            {"탐지일":"2026-12-14","탐지정책":"고객조회 과다","탐지건수":1},
            {"탐지일":"2026-12-15","탐지정책":"고객 다운로드 과다","탐지건수":1},
            {"탐지일":"미확인","탐지정책":"고객 다운로드 과다","탐지건수":1},
        ])

    def test_employee_and_jdbc_legacy_title_ignored(self):
        from app.api.v1.employees import EmployeeInput, save_employee, employees
        from app.api.v1.hr import ConnectionSettings
        from app.api.v1.reviews import Profile
        from app.roster import Directory
        from app.models import Employee
        with Session(database()) as db:
            data = EmployeeInput(user_id="test-1",user_name="Test",department="업무",position="legacy-secret")
            created = save_employee(data,db)
            stored = db.get(Employee,created["id"])
            self.assertEqual(stored.position,"")
            stored.position = "old-secret"; db.flush()
            self.assertNotIn("position",employees(db)[0])
            self.assertNotIn("position",Directory(db).profile("test-1","Test"))
            save_employee(data,db,created["id"])
            self.assertEqual(stored.position,"old-secret")
        self.assertNotIn("position",Profile(version=1,user_name="Test",department="업무",email="",position="legacy").model_dump())
        self.assertNotIn("position",ConnectionSettings(field_mapping={"user_id":"EMP_NO","position":"TITLE"}).field_mapping)

    def test_legacy_title_excluded_from_new_materials(self):
        from types import SimpleNamespace as NS
        from app.materials import build
        from app.api.v1.templates import default_template, snapshot, render, position_columns, TemplateColumn
        from pydantic import ValidationError
        stamp = datetime(2026,12,14,2,tzinfo=timezone.utc)
        root = NS(id=1,offense_id=1,config={"name":"다운로드"},review={
            "version":1,"draft":{"subject":"제목","body":"확인 {{position}} / {{log.position}}"},
            "templates":{"excel":{**snapshot(default_template("excel")), "id":5,
                "columns":[{"label":"직급","variable":"position"},{"label":"Raw 직급","variable":"log.position"},
                           {"label":"발생일시","variable":"log.devicetime","format":"kst"}]}}})
        offense = NS(id=1,detected_at=stamp)
        row = NS(offense_id=1,payload={"devicetime":int(stamp.timestamp()*1000),"position":"raw-secret"})
        values = {"user_id":"test-1","user_name":"Test","service":"업무","policy":"다운로드","department":"팀","position":"employee-secret"}
        material, excel, rows = build(root,[(root,offense,None,[row],values,None)],{"position":"profile-secret"})
        self.assertEqual(material["summary"],[{"탐지일":"2026-12-14","탐지정책":"다운로드","탐지건수":1}])
        self.assertEqual(material["excel"]["headers"],["발생일시"])
        self.assertEqual(rows,[["2026-12-14 11:00:00"]])
        self.assertEqual(material["missing"],[])
        for value in ("직급","employee-secret","profile-secret","raw-secret"):
            self.assertNotIn(value,material["html"])
        self.assertEqual(render("{{position}}",{"position":"old-secret"}),"")
        self.assertEqual(position_columns([{"label":"직급","variable":"position"}])[0]["variable"],"user_id")
        with self.assertRaises(ValidationError):
            TemplateColumn(label="직급",variable="user_name")
        with self.assertRaises(ValidationError):
            TemplateColumn(label="Title",variable="position")


class Hotfix8Tests(unittest.TestCase):
    setUp=APITests.setUp
    # Independent fixtures for actual route tests, not production connections.
    def test_security_login_limit_and_audit_export(self):
        from app.access import add, Credentials
        from app.models import Audit
        from datetime import date
        import openpyxl, io
        with Session(self.app.state.engine) as db:
            add(db,Credentials(name="test-admin",password="demo-password-123"),"admin")
            db.add(Control(key="security:local",data={"login_attempts":3,"lockout_minutes":10}))
            db.commit()
        self.app.state.fixture=False
        failures.clear()
        for _ in range(3):
            self.assertEqual(self.client.post("/api/v1/access/login",json={"name":"test-admin","password":"wrong-password-123"}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/access/login",json={"name":"test-admin","password":"demo-password-123"}).status_code,429)
        failures.clear()
        self.assertEqual(self.client.post("/api/v1/access/login",json={"name":"test-admin","password":"demo-password-123"}).status_code,200)
        self.assertEqual(self.client.get("/api/v1/rc2/security").json()["lockout"],"3회 / 10분")
        with Session(self.app.state.engine) as db:
            row=db.scalars(select(Audit).order_by(Audit.id)).first()
            self.assertEqual(row.data["target"]["account"],"test-admin")
            self.assertEqual(row.data["status"],401)
            self.assertTrue(row.data["client_ip"])
            self.assertNotIn("wrong-password",str(row.data))
        day=datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        response=self.client.get("/api/v1/rc2/audit-export",params={"start":day,"end":day})
        self.assertEqual(response.status_code,200,response.text[:200] if response.status_code!=200 else "")
        book=openpyxl.load_workbook(io.BytesIO(response.content),read_only=True)
        records=list(book.active.values)
        self.assertIn("접속 IP",records[0])
        self.assertTrue(any(429 in row for row in records[1:]))
        failures.clear()

    def test_catalog_sync_schedule_and_preserve_local(self):
        from app.api.v1.catalog_sync import tick, KEY
        from app.models import Dispatch, Offense
        calls=[]
        def handler(req):
            calls.append((req.method,req.url.path))
            if req.url.path.endswith("/log_sources"):
                return httpx.Response(206,json=[{"id":21,"name":"Remote name"},{"id":22,"name":"New source"}],
                                      headers={"Content-Range":"items 0-1/2"})
            if req.url.path.endswith("/rules"):
                return httpx.Response(206,json=[{"id":31,"name":"Remote rule"}],headers={"Content-Range":"items 0-0/1"})
            raise AssertionError(req.url.path)
        state=self.app.state
        state.empty_profile=True
        state.connection=Options(mode="real",base_url="https://example.invalid",version="27.0",token="test",max_rows=10)
        state.test_transport=httpx.MockTransport(handler)
        with Session(state.engine) as db:
            db.add(Service(id=1,name="업무"));db.flush()
            db.add(LogSource(id=21,name="Local name",action="업무",service_id=1,active=False))
            db.add(LogSource(id=99,name="Local missing",action="업무"))
            db.commit()
        self.assertFalse(self.client.get("/api/v1/rc2/catalog-sync").json()["enabled"])
        r=self.client.put("/api/v1/rc2/catalog-sync",json={"enabled":True,"minutes":60,"sources":True,"rules":True})
        self.assertEqual(r.status_code,200,r.text)
        with Session(state.engine) as db:
            config=db.get(Control,KEY)
            config.data={**config.data,"next_at":(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()}
            db.commit()
        tick(self.app)
        with Session(state.engine) as db:
            local=db.get(LogSource,21)
            self.assertEqual((local.name,local.service_id,local.active),("Local name",1,False))
            self.assertIsNotNone(db.get(LogSource,22))
            self.assertIsNotNone(db.get(LogSource,99))
            self.assertIsNotNone(db.get(Rule,31))
            self.assertFalse(db.scalars(select(Offense)).all())
            self.assertFalse(db.scalars(select(Dispatch)).all())
        report=self.client.get("/api/v1/rc2/catalog-sync").json()
        self.assertEqual(len(report["runs"]),2)
        self.assertEqual(report["runs"][1]["name_difference_count"],1)
        self.assertEqual(report["runs"][1]["not_returned_count"],1)
        self.assertTrue(all(method=="GET" for method,path in calls))
        state.connection=state.connection.model_copy(update={"base_url":"https://different.invalid"})
        self.assertEqual(self.client.post("/api/v1/sync/sources").status_code,409)
        with Session(state.engine) as db:
            config=db.get(Control,KEY);config.data={**config.data,"next_at":(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()};db.commit()
        tick(self.app)
        self.assertEqual(self.client.get("/api/v1/rc2/catalog-sync").json()["runs"][0]["status"],"보류")
        self.assertEqual(len(calls),2)

    def test_catalog_disabled_and_manual_mock(self):
        self.assertEqual(self.client.put("/api/v1/rc2/catalog-sync",json={"enabled":True,"minutes":60}).status_code,409)
        r=self.client.post("/api/v1/sync/sources")
        self.assertEqual(r.status_code,200,r.text)
        result=self.client.get("/api/v1/rc2/catalog-sync").json()
        self.assertEqual(result["runs"][0]["status"],"완료")
        self.assertFalse(result["enabled"])

    def test_batch_rejects_invalid_or_duplicate(self):
        api="/api/v1/reviews"
        self.assertEqual(self.client.post(api+"/batch-transition",json={"targets":[{"id":1,"version":0}],"action":"소명 완료","reason":"x"}).status_code,422)
        self.assertEqual(self.client.post(api+"/batch-transition",json={"targets":[{"id":1,"version":0}]*2,"action":"제외","reason":"x"}).status_code,422)
        self.assertEqual(self.client.post(api+"/batch-excel",json=[{"id":1,"version":0}]*2).status_code,422)
        self.assertEqual(self.client.post(api+"/batch-excel",json=[]).status_code,422)


    def test_batch_preflight_and_valid_exclusion(self):
        from app.api.v1.reviews import batch_transition, BulkTransition
        from app.models import Subject, Dispatch
        from fastapi import HTTPException
        engine=database()
        with patch(__name__+".database",return_value=engine):
            PolicyScopeTests().collect_case(daily=True)
        with Session(engine) as db:
            root=db.scalars(select(Subject)).one()
            root.review={"stage":"메일 작성","version":1}
            db.flush()
            valid={"id":root.id,"version":1}
            with self.assertRaises(HTTPException):
                batch_transition(BulkTransition(targets=[valid,{"id":999999,"version":1}],action="제외",reason="테스트"),db)
            self.assertEqual(root.review["stage"],"메일 작성")
            root.review={**root.review,"stage":"발송 대기"}
            with self.assertRaises(HTTPException):
                batch_transition(BulkTransition(targets=[valid],action="제외",reason="승인 우회 금지"),db)
            root.review={**root.review,"stage":"메일 작성"}
            result=batch_transition(BulkTransition(targets=[valid],action="제외",reason="업무 확인"),db)
            self.assertEqual(result["count"],1)
            self.assertEqual(root.progress,"소명 제외")
            self.assertEqual(root.review["stage"],"제외")
            self.assertIn("업무 확인",root.review["history"][-1]["action"])
            self.assertFalse(db.scalars(select(Dispatch)).all())

    def test_catalog_incomplete_page_no_partial_registration(self):
        from app.api.v1.catalog_sync import tick, KEY
        state=self.app.state
        state.empty_profile=True
        state.connection=Options(mode="real",base_url="https://example.invalid",version="27.0",token="test",max_rows=1)
        state.test_transport=httpx.MockTransport(lambda req:httpx.Response(206,json=[{"id":51,"name":"Dup"}],
                                                  headers={"Content-Range":"items 0-0/2"}))
        r=self.client.put("/api/v1/rc2/catalog-sync",json={"enabled":True,"minutes":60,"sources":True,"rules":False})
        self.assertEqual(r.status_code,200,r.text)
        with Session(state.engine) as db:
            config=db.get(Control,KEY);config.data={**config.data,"next_at":(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()};db.commit()
        tick(self.app)
        with Session(state.engine) as db:
            self.assertIsNone(db.get(LogSource,51))
        result=self.client.get("/api/v1/rc2/catalog-sync").json()
        self.assertEqual(result["runs"][0]["status"],"실패")


if __name__ == "__main__":
    unittest.main(verbosity=2)
