import re
import ssl
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ..core.config import Settings


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    mode: Literal["mock", "real"] = "mock"
    base_url: str = Field("", max_length=512)
    version: str = Field("", pattern=r"^(?:[0-9]{1,3}(?:\.[0-9]{1,3})?)?$")
    verify_ssl: bool = True
    ca_pem: str = Field("", max_length=65536, exclude=True, repr=False)
    token: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    connect_timeout: int = Field(5, ge=1, le=30)
    search_timeout: int = Field(20, ge=1, le=120)
    max_rows: int = Field(10, ge=1, le=100)
    max_minutes: int = Field(60, ge=1, le=1440)
    auto_collect: bool = False
    interval_minutes: int = Field(30, ge=5, le=1440)

    @field_validator("base_url")
    @classmethod
    def origin(cls, value):
        if not value:
            return value
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment or parsed.username is not None or parsed.port == 0 or parsed.netloc.endswith(":")
                or not re.fullmatch(r"[a-zA-Z0-9.\[\]:-]+", parsed.netloc)):
            raise ValueError("HTTPS 콘솔 주소를 확인하세요.")
        return "https://" + parsed.netloc.lower()

    @field_validator("token")
    @classmethod
    def valid_token(cls, value):
        if not re.fullmatch(r"[!-~]{0,4096}", value.get_secret_value()):
            raise ValueError("SEC 형식을 확인하세요.")
        return value

    def ssl_context(self):
        if not self.verify_ssl:
            return False
        context = ssl.create_default_context()
        if self.ca_pem:
            context.load_verify_locations(cadata=self.ca_pem)
        return context

    def public(self):
        return {**self.model_dump(), "has_token": bool(self.token.get_secret_value()), "has_ca": bool(self.ca_pem)}

    @classmethod
    def from_env(cls, settings: Settings):
        return cls(mode=settings.qradar_mode, base_url=settings.qradar_console_url,
                   version=settings.qradar_version, token=settings.qradar_sec_token,
                   ca_pem=Path(settings.qradar_ca_file).read_text("ascii") if settings.qradar_ca_file else "")
