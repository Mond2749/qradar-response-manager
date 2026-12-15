"""SMTP 수락과 배달을 구분한다. DATA 이후 연결 단절은 재시도하지 않는다."""
import os
from pathlib import Path
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Server(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    host: str = Field("", max_length=253, pattern=r"^[a-zA-Z0-9.-]*$")
    port: int = Field(587, ge=1, le=65535)
    tls: Literal["STARTTLS", "SSL", "none"] = "STARTTLS"
    timeout: int = Field(10, ge=1, le=60)
    username: str = Field("", max_length=254)
    password: SecretStr = SecretStr("")
    enabled: bool = False
    domains: list[str] = Field(default_factory=list, max_length=100)
    required_addresses: list[str] = Field(default_factory=list,max_length=50)
    policy_senders: dict[int,str] = Field(default_factory=dict,max_length=200)
    tests: list[str] = Field(default_factory=list, max_length=50)
    max_mb: int = Field(10, ge=1, le=25)
    max_batch: int = Field(10, ge=1, le=100)
    mask: list[str] = Field(default_factory=list, max_length=100)


class Settings(Server):
    sender: str = ""
    display: str = Field("", max_length=80, pattern=r"^[^\r\n]*$")
    revision: str = Field(default_factory=lambda: uuid4().hex)


def settings(request):
    return getattr(request.app.state, "smtp", Settings(revision=""))


def address(value):
    if (len(value) > 254 or ".." in value or not re.fullmatch(
            r"[a-zA-Z0-9_+%-]+(?:\.[a-zA-Z0-9_+%-]+)*@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", value)):
        raise HTTPException(422, "단일 이메일 주소를 확인하세요.")
    return value


def validate(cfg, *, sending=False):
    if not cfg.host or bool(cfg.username) != bool(cfg.password.get_secret_value()):
        raise HTTPException(422, "SMTP 서버 및 인증 정보를 확인하세요.")
    local = cfg.host in ("127.0.0.1","localhost")
    if not local and os.getenv("QRM_ENVIRONMENT","mock") != "production":
        raise HTTPException(403, "Mock과 사내 검증 환경에서는 로컬 Mailpit만 허용합니다.")
    if not local and cfg.host.lower() not in os.getenv("QRM_SMTP_HOSTS","").lower().split(","):
        raise HTTPException(403, "관리자가 허용한 SMTP 호스트만 사용할 수 있습니다.")
    if not local and not cfg.domains:
        raise HTTPException(422, "허용 도메인을 등록하세요.")
    if cfg.tls == "none" and (cfg.username or cfg.host not in ("127.0.0.1", "localhost")):
        raise HTTPException(422, "평문은 로컬 무인증 테스트만 지원합니다.")
    if sending:
        if not cfg.enabled:
            raise HTTPException(409, "SMTP 발송이 비활성화되어 있습니다.")
        address(cfg.sender)


def envelope(mail):
    if any(c in mail["recipient"]+mail["cc"] for c in "\r\n"):
        raise HTTPException(422,"주소 형식 오류")
    recipients = [address(x.strip()) for x in mail["recipient"].split(",")]
    if mail["cc"]:
        recipients.extend(address(x.strip()) for x in mail["cc"].split(","))
    if len(set(x.casefold() for x in recipients)) != len(recipients):
        raise HTTPException(422, "수신·참조 중복을 확인하세요.")
    return recipients


def check_domains(cfg, mail):
    domains = {d.lower() for d in cfg.domains} or {"example.invalid"}
    if any(a.rsplit("@",1)[1].lower() not in domains for a in envelope(mail)):
        raise HTTPException(403, "허용 도메인 밖의 수신 또는 참조 주소입니다.")


def tls_context():
    return ssl.create_default_context(cafile=os.getenv("QRM_SMTP_CA") or None)


def deliver(cfg, mail=None, attachment=None):
    validate(cfg, sending=mail is not None)
    result = {"accepted":[], "refused":[]}
    if mail is not None:
        from email.utils import formataddr
        check_domains(cfg, mail)
        recipients = envelope(mail)
        msg = EmailMessage(policy=SMTP)
        msg["From"], msg["To"], msg["Subject"] = formataddr((cfg.display, cfg.sender)), mail["recipient"], mail["subject"]
        if mail["cc"]:
            msg["Cc"] = mail["cc"]
        msg["Date"], msg["Message-ID"] = formatdate(localtime=False), mail.get("message_id") or make_msgid(domain=cfg.sender.split("@")[1])
        result["message_id"] = str(msg["Message-ID"])
        msg.set_content(mail["html"].encode("utf-8"), maintype="text", subtype="html", cte="base64")
        msg.set_param("charset", "utf-8")
        if attachment is not None:
            msg.add_attachment(attachment, maintype="application",
                               subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=mail["filename"])
        content = msg.as_bytes()
    connection = None
    submitted = False
    try:
        if cfg.tls == "SSL":
            connection = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=cfg.timeout, context=tls_context())
        else:
            connection = smtplib.SMTP(cfg.host, cfg.port, timeout=cfg.timeout)
        connection.ehlo_or_helo_if_needed()
        if cfg.tls == "STARTTLS":
            connection.starttls(context=tls_context())
            connection.ehlo()
        if cfg.username:
            connection.login(cfg.username, cfg.password.get_secret_value())
        if mail is None:
            return {**result, "state":"연결 성공" if connection.noop()[0] == 250 else "실패"}
        if connection.mail(cfg.sender)[0] != 250:
            return {**result, "state":"실패"}
        pending = []
        for recipient in recipients:
            code, _ = connection.rcpt(recipient)
            if code in (250, 251, 252):
                pending.append(recipient)
            else:
                result["refused"].append(recipient)
        if not set(recipients[:len(mail["recipient"].split(","))]) <= set(pending):
            return {**result, "state":"실패"}
        submitted = True
        code, _ = connection.data(content)
        if code != 250:
            return {**result, "state":"실패" if 400 <= code < 600 else "결과 불명확"}
        return {**result, "accepted":pending, "state":"부분 수락" if result["refused"] else "수락"}
    except smtplib.SMTPDataError:
        return {**result, "state":"실패"}
    except (OSError, ValueError, RuntimeError):
        return {**result, "state":"결과 불명확" if submitted else "실패"}
    finally:
        if connection:
            connection.close()
