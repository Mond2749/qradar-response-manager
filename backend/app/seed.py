"""이미 초기화된 DB에서는 사용자 변경과 삭제를 유지한다."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import PolicyInput, save_policy
from .core.config import Settings
from .database import engine_for
from .models import Employee, Policy, Roster, Rule, Service
from .qradar.mock import RULES, EXTRA, SOURCES, demo_row
from .models import DemoVersion, LogSource
from .aql import EVENTS, BY_USER


def base_seed(db: Session):
    if db.scalar(select(Roster.id)):
        return
    db.add_all(Rule(id=k, name=v) for k, v in RULES.items())
    for name, title in [("CandyTops", "문서 반출 검토"), ("CandyMobile", "모바일 접근 검토")]:
        service = Service(name=name)
        db.add(service)
        db.flush()
        save_policy(db, Policy(), PolicyInput(
            service_id=service.id, name=title, keywords=[name, "공통 반출"],
            aql=EVENTS,
        ))
    roster = Roster(columns={k: k for k in ("user_id", "user_name", "email")})
    db.add(roster)
    db.flush()
    for actor, alias in [("A", "a"), ("B", "b"), ("C", ""), ("D", "d1"), ("D", "d2")]:
        row = demo_row(actor)
        db.add(Employee(roster_id=roster.id, user_id=row["user_id"], user_name=row["user_name"],
                        email=f"{alias}@example.invalid" if alias else ""))


def seed(db: Session):
    from .models import Control, Offense
    deployment=db.get(Control,"deployment")
    if ((deployment and deployment.data["environment"]!="mock")
            or db.scalar(select(Offense.id).where(Offense.origin!="mock").limit(1))):
        raise RuntimeError("검증 또는 운영 DB에 합성 자료를 넣을 수 없습니다.")
    base_seed(db)
    db.flush()
    if db.get(DemoVersion, 3):
        return
    db.add(DemoVersion(id=3))
    systems = []
    for original, label in [("CandyTops", "캔디탑스"), ("CandyMobile", "캔디모바일")]:
        service = db.scalar(select(Service).filter_by(name=label))
        if not service:
            service = db.scalar(select(Service).filter_by(name=original))
            if service:
                service.name = label
        systems.append(service)
    for rid, name in EXTRA.items():
        if rid != 4190 and not db.get(Rule, rid):
            db.add(Rule(id=rid, name=name))
    for sid, (name, action) in SOURCES.items():
        service = systems[int(sid in (3, 4))]
        if not db.get(LogSource, sid):
            db.add(LogSource(id=sid, name=name, action=action,
                             service_id=service.id if service and sid != 99 else None))
    db.flush()
    from .models import Extraction, PolicySource
    for i, title in enumerate(["문서 반출 검토", "모바일 접근 검토"]):
        if not systems[i]:
            continue
        policy = db.scalar(select(Policy).filter_by(name=title, service_id=systems[i].id))
        if policy:
            ex = db.get(Extraction, policy.id)
            if ex.aql == "SELECT user_id, user_name, marker, action FROM events":
                ex.aql = EVENTS
            policy.explanation = title
            db.add(PolicySource(policy_id=policy.id, source_id=1 if not i else 3))
    for rid, sid in [(4101, 1), (4102, 1), (4103, 2), (4104, 3), (4105, 4), (4106, 5)]:
        source = db.get(LogSource, sid)
        if not source.service_id or db.scalar(select(Policy.id).filter_by(name=EXTRA[rid])):
            continue
        by_user = rid in (4103, 4104)
        save_policy(db, Policy(), PolicyInput(
            service_id=source.service_id, name=EXTRA[rid], explanation=EXTRA[rid].split(" ", 1)[1],
            source_ids=[sid], rule_ids=[rid], aql=BY_USER if by_user else EVENTS,
            identity_mode={4101: "field", 4104: "custom"}.get(rid, "events"),
            query_mode="user" if by_user else ("custom" if rid == 4105 else "offense"),
            identity_aql=EVENTS.replace("*", 'DISTINCT "user_id"'),
        ))


if __name__ == "__main__":
    with Session(engine_for(Settings())) as session, session.begin():
        seed(session)
