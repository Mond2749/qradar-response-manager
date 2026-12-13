"""로컬 소명 업무만 변경한다. QRadar와 메일 계층에는 의존하지 않는다."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from ...database import DB
from ...models import PROGRESS_STATES, Offense, ProgressHistory, Subject

router = APIRouter(prefix="/subjects", tags=["소명 진행 상태"])


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(gt=0, le=2147483647)
    version: int = Field(ge=0)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    targets: list[Target] = Field(min_length=1)
    progress: str
    reason: str = Field("", max_length=1000)
    review_comment: str | None = Field(None, max_length=4000)
    response_text: str | None = Field(None, max_length=10000)

    @field_validator("progress")
    @classmethod
    def valid_progress(cls, value):
        if value not in PROGRESS_STATES:
            raise ValueError("지원하지 않는 소명 상태입니다.")
        return value


def current_actor():
    # 사용자 인증 도입 시 서버의 로그인 사용자로 교체한다.
    return "로컬 담당자"


@router.patch("/progress")
def change_progress(data: Change, db: DB):
    versions = {target.id: target.version for target in data.targets}
    if len(versions) != len(data.targets):
        raise HTTPException(422, "선택한 소명 건이 중복됩니다.")
    if len(versions) > 1 and (data.response_text is not None or data.review_comment is not None):
        raise HTTPException(422, "개별 소명 내용과 검토 의견은 한 건씩 입력하세요.")
    cases = db.scalars(select(Subject).join(Offense).where(
        Subject.id.in_(versions), Offense.status == "수집 완료"
    ).order_by(Subject.id).with_for_update(of=Subject)).all()
    if len(cases) != len(versions) or any(row.progress_version != versions[row.id] for row in cases):
        raise HTTPException(409, "변경되었거나 처리할 수 없는 건이 있습니다. 목록을 새로고침하세요.")
    if data.progress == "소명 제외" and not data.reason and any(row.progress != data.progress for row in cases):
        raise HTTPException(422, "소명 제외 사유를 입력하세요.")

    now = datetime.now(timezone.utc)
    changed = 0
    for row in cases:
        previous = row.progress
        review = row.review_comment if data.review_comment is None else data.review_comment
        response = row.response_text if data.response_text is None else data.response_text
        exclusion = (data.reason or row.exclusion_reason) if data.progress == "소명 제외" else ""
        if (previous, row.review_comment, row.response_text, row.exclusion_reason) == (
            data.progress, review, response, exclusion
        ):
            continue
        if previous != data.progress:
            row.completed_at = now if data.progress == "소명 완료" else None
        row.progress = data.progress
        row.progress_version += 1
        row.review_comment, row.response_text, row.exclusion_reason = review, response, exclusion
        db.add(ProgressHistory(
            subject_id=row.id, version=row.progress_version, previous=previous, current=row.progress,
            changed_at=now, actor=current_actor(), reason=data.reason, review_comment=review,
            response_text=response, exclusion_reason=exclusion,
        ))
        changed += 1
    return {"changed": changed}


@router.get("/history")
def history(db: DB, subject_id: int | None = None):
    query = (select(ProgressHistory, Subject).join(Subject).join(Offense, Subject.offense_id == Offense.id)
             .where(Offense.status == "수집 완료").order_by(ProgressHistory.id.desc()))
    if subject_id is not None:
        query = query.where(Subject.id == subject_id)
    return [{
        "id": item.id, "subject_id": case.id, "offense_id": case.offense_id,
        "policy_id": case.policy_id, "policy": case.config.get("name"), "user_id": case.user_id,
        "previous": item.previous, "current": item.current, "changed_at": item.changed_at,
        "actor": item.actor, "reason": item.reason, "review_comment": item.review_comment,
        "exclusion_reason": item.exclusion_reason,
        **({"response_text": item.response_text} if subject_id is not None else {}),
    } for item, case in db.execute(query)]


@router.get("/stats")
def stats(db: DB):
    counts = dict.fromkeys(PROGRESS_STATES, 0)
    rows = db.execute(select(Subject.progress, func.count(Subject.id)).join(Offense)
                      .where(Offense.status == "수집 완료").group_by(Subject.progress))
    for state, count in rows:
        counts[state] = count
    total = sum(counts.values())
    denominator = total - counts["소명 제외"]
    done = counts["소명 완료"]
    return {"total": total, "counts": counts, "unfinished": denominator - done,
            "completion_rate": round(100 * done / denominator, 1) if denominator else 0}
