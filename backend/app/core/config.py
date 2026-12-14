from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    backend_port: int = Field(8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARN", "WARNING", "ERROR"] = "INFO"
    qradar_mode: Literal["mock", "real"] = "mock"
    qradar_console_url: str = ""
    qradar_sec_token: SecretStr = SecretStr("")
    qradar_version: str = ""
    qradar_ca_file: str = ""
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 55432
    postgres_db: str = "qrm_demo"
    postgres_user: str = "qrm_demo"
    postgres_password: str = Field("local-demo-only", repr=False)
    qrm_hr_jdbc_enabled: bool = False
    qrm_hr_allowed_hosts: str = ""
    qrm_jdbc_driver_dir: str = ""
    qrm_java_home: str = ""
    qrm_jdbc_worker_classes: str = ""
