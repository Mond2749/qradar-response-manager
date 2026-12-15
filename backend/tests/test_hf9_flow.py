"""합성 QRadar와 메모리 SMTP를 사용한 실제 인증·승인·첨부 통합 검사."""
from io import BytesIO
from secrets import token_urlsafe
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.access import Credentials, add
from app.core.config import Settings
from app.main import create_app
from app.models import Dispatch, Employee, LogRow, Subject
import test_rc2


def cells(content):
    return list(load_workbook(BytesIO(content)).active.values)


def test_authenticated_evidence_to_dispatch():
    def workflow(db, subject, offense):
        app = create_app(Settings(_env_file=None, qradar_mode="mock"))
        app.state.engine = db.get_bind()
        secret = token_urlsafe(24)
        add(db, Credentials(name="demo-reviewer", password=secret), "admin")
        db.add(Employee(roster_id=subject.roster_id, user_id="user-b", user_name="Person B",
                        email="b@example.invalid"))
        db.commit()
        api = TestClient(app, base_url="http://testserver/api/v1/", headers={"X-QRM":"1"})
        assert api.get("reviews").status_code == 401
        assert api.post("access/login", json={"name":"demo-reviewer","password":secret}).is_success
        assert api.put("mail/settings", json={"host":"localhost","tls":"none","enabled":True,
                                              "mask":["log.dept"]}).is_success
        assert api.put("mail/sender", json={"email":"robot@example.invalid"}).is_success
        reviews = {r["offenses"][0]:r["id"] for r in api.get("reviews").json()}
        a, b, duplicate = (reviews[k] for k in (12, 13, 14))
        assert api.post("reviews/decide", json={"action":"request",
            "targets":[{"id":key,"version":0} for key in (a,b,duplicate)]}).is_success
        columns = [{"label":"ID","variable":"log.EMP_NO"},{"label":"부서","variable":"log.DEPT"}]
        for key in (a,b,duplicate):
            assert api.put(f"reviews/{key}/excel-settings",json={"version":1,"columns":columns}).is_success
        bundle = api.post("reviews/batch-excel",json=[{"id":k,"version":2} for k in (a,b)])
        with ZipFile(BytesIO(bundle.content)) as archive:
            assert len(archive.namelist()) == 2
            for key, uid in [(a, "user-a"),(b, "user-b")]:
                assert cells(archive.read(f"review-{key}.xlsx"))[1:] == [(uid,"***")]*33

        def draft(key, version, recipient, cc=""):
            return api.put(f"reviews/{key}/draft",json={"version":version, "recipient":recipient, "cc":cc,
                "subject":"합성 검토", "body":"<p>{{log.EMP_NO}} {{log.DEPT}}</p>"})

        def approve(key):
            preview = api.get(f"reviews/{key}/materials").json()
            assert sum(row["탐지건수"] for row in preview["summary"]) == 33
            assert "user-b" not in preview["html"] and "가상부서B" not in preview["html"]
            assert "<p>user-a ***</p>" in preview["html"]
            return api.post(f"mail/{key}/approve",json={"version":preview["version"],
                "fingerprint":preview["fingerprint"], "manual_reason":"합성 명단과 본인 주소 대조"})

        assert draft(a,2,"a@example.invalid","A@example.invalid").status_code == 422
        assert draft(a,2,"b@example.invalid").is_success
        assert approve(a).status_code == 409
        assert draft(a,3,"a@example.invalid").is_success
        assert draft(duplicate,2,"a@example.invalid").is_success
        version = approve(a).json()["version"]
        assert approve(duplicate).status_code == 409
        assert api.post("reviews/batch-transition",json={"action":"제외","reason":"우회 방지",
            "targets":[{"id":a,"version":version}]}).status_code == 409
        approved = db.scalars(select(Dispatch)).one()
        assert cells(approved.attachment) == [("ID","부서")]+[("user-a","***")]*33
        assert api.get(f"mail/{b}/archive/{approved.id}").status_code == 404
        log = db.scalar(select(LogRow).filter_by(subject_id=a))
        original = log.payload
        log.payload = {**original,"unused":"수정됨"}
        db.commit()
        with patch("smtplib.SMTP") as relay:
            conn = relay.return_value
            conn.mail.return_value = conn.rcpt.return_value = conn.data.return_value = (250,b"ok")
            def send():
                return api.post(f"mail/{a}/send", json={"version":version})
            assert send().status_code == 409
            relay.assert_not_called()
            log.payload = original
            db.commit()
            assert send().json() == {"state":"수락","stage":"소명 진행"}
            assert send().status_code == 409
            conn.data.assert_called_once()
        db.refresh(approved)
        assert approved.snapshot["mail"]["message_id"] == approved.result["message_id"]
        assert approve(duplicate).status_code == 409
        assert api.get(f"reviews/{b}").json()["stage"] == "메일 작성"
        assert api.post("access/logout").is_success
        api.close()

    test_rc2.PolicyScopeTests().collect_case(daily=True, hook=workflow, additional=[
        {**test_rc2.EVENT, "id":13, "offense_source":"user-b"}, {**test_rc2.EVENT, "id":14}])
