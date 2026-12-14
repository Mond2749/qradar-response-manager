from datetime import datetime

from sqlalchemy import Text, CheckConstraint, func, JSON, DateTime, ForeignKey, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Service(Base):
    __tablename__ = "service"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    active: Mapped[bool] = mapped_column(default=True)


    description: Mapped[str] = mapped_column(default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Policy(Base):
    __tablename__ = "policy"
    __table_args__ = (UniqueConstraint("service_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("service.id"))
    name: Mapped[str]
    description: Mapped[str] = mapped_column(default="")
    severity: Mapped[str] = mapped_column(default="중간")
    active: Mapped[bool] = mapped_column(default=True)
    deadline_days: Mapped[int] = mapped_column(default=0, server_default="0")
    description_keywords: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    exclude_keywords: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    keyword_mode: Mapped[str] = mapped_column(default="contains", server_default="contains")
    keyword_logic: Mapped[str] = mapped_column(default="OR", server_default="OR")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    mail_template: Mapped[str | None]
    summary_template: Mapped[str | None]
    explanation: Mapped[str] = mapped_column(default="", server_default="")
    excel_template: Mapped[str | None]


class Extraction(Base):
    __tablename__ = "extraction"
    policy_id: Mapped[int] = mapped_column(ForeignKey("policy.id", ondelete="CASCADE"), primary_key=True)
    summary_aql: Mapped[str] = mapped_column(default="", server_default="")
    summary_fields: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    aql: Mapped[str] = mapped_column(default="")
    identity_mode: Mapped[str] = mapped_column(default="events", server_default="events")
    offense_field: Mapped[str] = mapped_column(default="offense_source", server_default="offense_source")
    identity_aql: Mapped[str] = mapped_column(default="", server_default="")
    query_mode: Mapped[str] = mapped_column(default="offense", server_default="offense")
    minutes: Mapped[int] = mapped_column(default=60, server_default="60")
    max_rows: Mapped[int] = mapped_column(default=500, server_default="500")
    timeout: Mapped[int] = mapped_column(default=15, server_default="15")
    fields: Mapped[list] = mapped_column(JSON, default=lambda: ["marker", "action"])
    user_id_field: Mapped[str] = mapped_column(default="user_id")
    user_name_field: Mapped[str] = mapped_column(default="user_name")
    field_mapping: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    aggregation: Mapped[dict] = mapped_column(JSON, default=dict)


class Rule(Base):
    __tablename__ = "qradar_rule"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]


    rule_type: Mapped[str] = mapped_column(default="custom", server_default="custom")
    description: Mapped[str] = mapped_column(default="", server_default="")
    active: Mapped[bool] = mapped_column(default=True, server_default="true")


class RuleMapping(Base):
    __tablename__ = "rule_mapping"
    rule_id: Mapped[int] = mapped_column(ForeignKey("qradar_rule.id"), primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policy.id"), primary_key=True)
    source: Mapped[str]


class Offense(Base):
    __tablename__ = "offense"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("qradar_rule.id"))
    raw_json: Mapped[dict | None] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    description: Mapped[str | None]
    offense_type: Mapped[str | None]
    offense_source: Mapped[str | None]
    qradar_status: Mapped[str | None]
    logsource_ids: Mapped[list | None] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    first_persisted_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_updated_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_persisted_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    origin: Mapped[str | None]
    manual_policy_id: Mapped[int | None] = mapped_column(ForeignKey("policy.id"))
    event: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    reason: Mapped[str] = mapped_column(default="", server_default="")
    service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id"))
    policy_id: Mapped[int | None] = mapped_column(ForeignKey("policy.id"))
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str]


class Roster(Base):
    __tablename__ = "roster_import"
    id: Mapped[int] = mapped_column(primary_key=True)
    columns: Mapped[dict] = mapped_column(JSON)


class Employee(Base):
    __tablename__ = "employee"
    id: Mapped[int] = mapped_column(primary_key=True)
    department: Mapped[str] = mapped_column(default="", server_default="")
    position: Mapped[str] = mapped_column(default="", server_default="")
    manual: Mapped[bool] = mapped_column(default=False,server_default="false")
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster_import.id"), index=True)
    user_id: Mapped[str]
    user_name: Mapped[str]
    email: Mapped[str]


class HRConnectionSettings(Base):
    __tablename__ = "hr_connection_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_hr_connection_settings_singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(default="", server_default="")
    database_type: Mapped[str] = mapped_column(default="Other", server_default="Other")
    driver_id: Mapped[str] = mapped_column(default="", server_default="")
    jdbc_url: Mapped[str] = mapped_column(default="", server_default="")
    username: Mapped[str] = mapped_column(default="", server_default="")
    timeout_seconds: Mapped[int] = mapped_column(default=10, server_default="10")
    max_rows: Mapped[int] = mapped_column(default=1000, server_default="1000")
    sql: Mapped[str] = mapped_column(Text, default="", server_default="")
    field_mapping: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")


class HRSyncRun(Base):
    __tablename__ = "hr_sync_run"
    __table_args__ = (
        CheckConstraint("status IN ('staged', 'completed', 'cancelled', 'failed')",
                        name="ck_hr_sync_run_status"),
        CheckConstraint("row_count >= 0 AND staged_count >= 0 AND invalid_count >= 0",
                        name="ck_hr_sync_run_counts"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str]
    driver_id: Mapped[str]
    query_sha256: Mapped[str]
    field_mapping: Mapped[dict] = mapped_column(JSON)
    row_count: Mapped[int] = mapped_column(default=0, server_default="0")
    staged_count: Mapped[int] = mapped_column(default=0, server_default="0")
    invalid_count: Mapped[int] = mapped_column(default=0, server_default="0")
    invalid_row_numbers: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    trace_id: Mapped[str] = mapped_column(default="", server_default="")
    failure_reason: Mapped[str] = mapped_column(default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HRStagedEmployee(Base):
    __tablename__ = "hr_staged_employee"
    __table_args__ = (UniqueConstraint("run_id", "row_number", name="uq_hr_staged_employee_row"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("hr_sync_run.id", ondelete="CASCADE"), index=True)
    department: Mapped[str] = mapped_column(default="",server_default="")
    position: Mapped[str] = mapped_column(default="",server_default="")
    row_number: Mapped[int]
    user_id: Mapped[str]
    user_name: Mapped[str]
    email: Mapped[str]

PROGRESS_STATES = ("소명 대기", "소명 진행 중", "회신 완료", "검토 중", "소명 완료", "재소명 요청", "소명 제외")


class Subject(Base):
    __tablename__ = "subject_case"
    __table_args__ = (
        UniqueConstraint("offense_id", "user_id", "policy_id", name="uq_case_policy"),
        CheckConstraint(f"progress IN {PROGRESS_STATES!r}", name="ck_case_progress"),
        CheckConstraint("(progress = '소명 완료') = (completed_at IS NOT NULL)", name="ck_case_completed"),
        CheckConstraint("progress <> '소명 제외' OR trim(exclusion_reason) <> ''", name="ck_case_exclusion"),
        UniqueConstraint("id", "offense_id", "user_id", "user_name"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    offense_id: Mapped[int] = mapped_column(ForeignKey("offense.id"))
    user_id: Mapped[str]
    user_name: Mapped[str]
    policy_id: Mapped[int] = mapped_column(ForeignKey("policy.id"))
    config: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster_import.id"))
    email: Mapped[str | None]
    status: Mapped[str]  # 명단 이메일 매핑 결과
    progress: Mapped[str] = mapped_column(default="소명 대기", server_default="소명 대기", index=True)
    review_parent: Mapped[int | None] = mapped_column(ForeignKey("subject_case.id"), index=True)
    review: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    progress_version: Mapped[int] = mapped_column(default=0, server_default="0")
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comment: Mapped[str] = mapped_column(default="", server_default="")
    response_text: Mapped[str] = mapped_column(default="", server_default="")
    exclusion_reason: Mapped[str] = mapped_column(default="", server_default="")


class ProgressHistory(Base):
    __tablename__ = "subject_progress_history"
    __table_args__ = (UniqueConstraint("subject_id", "version", name="uq_progress_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subject_case.id"))
    version: Mapped[int]
    previous: Mapped[str]
    current: Mapped[str]
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str]
    reason: Mapped[str]
    review_comment: Mapped[str]
    response_text: Mapped[str]
    exclusion_reason: Mapped[str]


class LogRow(Base):
    __tablename__ = "log_row"
    __table_args__ = (
        ForeignKeyConstraint(
            ["subject_id", "offense_id", "user_id", "user_name"],
            ["subject_case.id", "subject_case.offense_id", "subject_case.user_id", "subject_case.user_name"],
        ),
        UniqueConstraint("offense_id", "sequence"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    offense_id: Mapped[int] = mapped_column(ForeignKey("offense.id"))
    sequence: Mapped[int]
    subject_id: Mapped[int | None]
    user_id: Mapped[str]
    user_name: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)


class LogSource(Base):
    __tablename__ = "log_source"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    source_type: Mapped[str] = mapped_column(default="", server_default="")
    action: Mapped[str]
    service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id"), index=True)
    active: Mapped[bool] = mapped_column(default=True)


class PolicySource(Base):
    __tablename__ = "policy_source"
    policy_id: Mapped[int] = mapped_column(ForeignKey("policy.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("log_source.id", onupdate="CASCADE"), primary_key=True)


class ExceptionCondition(Base):
    __tablename__ = "exception_condition"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int | None]
    rule_name: Mapped[str | None]
    source_id: Mapped[int | None]
    keyword: Mapped[str | None]
    reason: Mapped[str]
    active: Mapped[bool]


class Decision(Base):
    __tablename__ = "offense_decision"
    id: Mapped[int] = mapped_column(primary_key=True)
    offense_id: Mapped[int] = mapped_column(ForeignKey("offense.id"), index=True)
    status: Mapped[str]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Execution(Base):
    __tablename__ = "aql_execution"
    id: Mapped[int] = mapped_column(primary_key=True)
    offense_id: Mapped[int] = mapped_column(index=True)
    policy_id: Mapped[int | None]
    user_id: Mapped[str | None]
    stage: Mapped[str]
    query: Mapped[str]
    status: Mapped[str]
    count: Mapped[int]
    elapsed_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CollectionPreview(Base):
    __tablename__ = "collection_preview"
    id: Mapped[str] = mapped_column(primary_key=True)
    mode: Mapped[str]
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    offense_ids: Mapped[list] = mapped_column(JSON)
    records: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CollectionRun(Base):
    __tablename__ = "collection_run"
    id: Mapped[str] = mapped_column(primary_key=True)
    mode: Mapped[str]
    status: Mapped[str] = mapped_column(index=True)
    scope: Mapped[dict] = mapped_column(JSON)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    trace_id: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(default="", server_default="")


class CollectionRunItem(Base):
    __tablename__ = "collection_run_item"
    __table_args__ = (UniqueConstraint("run_id", "offense_id", name="uq_collection_run_offense"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    stages: Mapped[dict] = mapped_column(JSON,default=dict,server_default="{}")
    run_id: Mapped[str] = mapped_column(ForeignKey("collection_run.id", ondelete="CASCADE"), index=True)
    offense_id: Mapped[int]
    status: Mapped[str]
    reason: Mapped[str] = mapped_column(default="", server_default="")
    trace_id: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LogRetentionPolicy(Base):
    __tablename__ = "log_retention_policy"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_log_retention_singleton"),
        CheckConstraint("retention_days IS NULL OR retention_days > 0", name="ck_log_retention_days"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    retention_days: Mapped[int | None]
    automatic_deletion: Mapped[bool] = mapped_column(default=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DocumentTemplate(Base):
    __tablename__ = "document_template"
    __table_args__ = (
        CheckConstraint("kind IN ('mail', 'summary', 'excel')", name="ck_document_template_kind"),
        CheckConstraint("policy_id IS NULL OR service_id IS NOT NULL", name="ck_document_template_policy_scope"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(index=True)
    name: Mapped[str]
    service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id"))
    policy_id: Mapped[int | None] = mapped_column(ForeignKey("policy.id"))
    subject_template: Mapped[str] = mapped_column(default="", server_default="")
    body_template: Mapped[str] = mapped_column(default="", server_default="")
    options: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    columns: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(default=True, server_default="true", index=True)
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TemplateRevision(Base):
    __tablename__ = "document_template_revision"
    __table_args__ = (UniqueConstraint("template_id", "version", name="uq_template_revision_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("document_template.id", ondelete="CASCADE"), index=True)
    version: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DemoVersion(Base):
    __tablename__ = "demo_version"
    id: Mapped[int] = mapped_column(primary_key=True)


class Dispatch(Base):
    __tablename__ = "mail_dispatch"
    __table_args__ = (UniqueConstraint("subject_id", "version", name="uq_mail_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subject_case.id"))
    version: Mapped[int]
    state: Mapped[str]
    snapshot: Mapped[dict] = mapped_column(JSON)
    attachment: Mapped[bytes] = mapped_column(deferred=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class Control(Base):
    __tablename__ = "rc_control"
    key: Mapped[str] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Audit(Base):
    __tablename__ = "rc_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
