from dataclasses import dataclass, field

from sqlalchemy import select

from .catalog import policy_data, rule_data
from .models import Decision, ExceptionCondition, Extraction, LogSource, Offense, Policy


@dataclass
class Classification:
    state: str
    reason: str = ""
    plans: list = field(default_factory=list)
    allowed: list = field(default_factory=list)


def normalize(raw):
    return {
        "id": raw["id"], "custom_action": raw.get("action"), "description": raw.get("description", ""),
        "start_time": raw["start_time"], "last_updated_time": raw.get("last_updated_time"),
        "offense_source": raw.get("offense_source"), "offense_type": raw.get("offense_type"),
        "source_ip": raw.get("source_ip"), "rules": raw["rules"],
        "source_ids": sorted({source["id"] for source in raw["log_sources"]}),
    }


def excluded_by(rule, event, conditions):
    for item in conditions:
        if item.rule_id and item.rule_id != rule["id"]:
            continue
        if item.source_id and item.source_id != rule.get("source_id"):
            continue
        if item.rule_name and item.rule_name.casefold() != rule["name"].casefold():
            continue
        title = rule["name"] if len(event["rules"]) > 1 else event["description"]
        if item.keyword and item.keyword.casefold() not in title.casefold():
            continue
        return f'조건 #{item.id} · {item.reason}'
    if rule.get("mock_default"):
        return "Mock 기본 탐지"
    return None


def classify(db, event):
    conditions = db.scalars(select(ExceptionCondition).filter_by(active=True).order_by(
        ExceptionCondition.rule_id.is_(None), ExceptionCondition.id)).all()
    allowed, removed = [], []
    for rule in event["rules"]:
        reason = excluded_by(rule, event, conditions)
        if reason:
            removed.append(f'{rule["name"]} ({rule["id"]}) · {reason}')
        else:
            allowed.append(rule)
    summary = " / ".join(removed)
    if not allowed:
        return Classification("제외" if removed else "미분류", summary or "룰 정보 없음")
    rules = {r["id"]: r for r in rule_data(db)}
    plans = {}
    issues = []
    for rule in allowed:
        rid = rule["id"]
        mapping = rules.get(rid)
        ids = [rule["source_id"]] if rule.get("source_id") else event["source_ids"]
        if not mapping:
            issues.append(("미분류", f"미등록 사용자 정의 룰 #{rid}"))
            continue
        if mapping["state"] in ("미매핑", "검토 필요", "비활성"):
            issues.append((mapping["state"], f'룰 #{rid} · {mapping["state"]}'))
            continue
        link, = mapping["candidates"]
        pid = link["policy_id"]
        config = policy_data(db.get(Policy, pid), db.get(Extraction, pid))
        for sid in ids:
            source = db.get(LogSource, sid)
            if not source or not source.service_id or not source.active:
                issues.append(("미분류", f"미분류 또는 비활성 로그소스 #{sid}"))
                continue
            if (source.service_id != link["service_id"] or sid not in event["source_ids"]
                    or sid not in config["source_ids"]):
                issues.append(("검토 필요", f"룰 #{rid} · 로그소스 #{sid} 정책 범위 충돌"))
                continue
            plan = plans.setdefault(pid, {**config, "service": link["service"], "actions": [],
                                          "sources": [], "rules": [], "pairs": []})
            plan["pairs"].append([rid, sid])
            for key, value in [("actions", source.action), ("sources", sid), ("rules", rid)]:
                if value not in plan[key]:
                    plan[key].append(value)
    if issues or not plans:
        state = issues[0][0] if len(issues) == 1 and not plans else "검토 필요"
        return Classification(state, " / ".join([reason for _, reason in issues] + removed), allowed=allowed)
    return Classification("분류 완료", summary, list(plans.values()), allowed)


def decision(db, offense, state, reason):
    if offense.status != state or offense.reason != reason:
        offense.status, offense.reason = state, reason
        db.flush()
        db.add(Decision(offense_id=offense.id, status=state, reason=reason))


def refresh_exclusions(db):
    """예외 설정 변경은 네트워크 조회 없이 반영한다. 기존 자료는 삭제하지 않는다."""
    db.flush()
    for offense in db.scalars(select(Offense)):
        if not offense.event:
            continue
        result = classify(db, offense.event)
        if result.state == "제외":
            decision(db, offense, result.state, result.reason)
        elif offense.status == "제외" or (offense.status == "수집 완료" and result.reason != offense.reason):
            decision(db, offense, "재검토", "예외 변경 · 다음 수집 시 재판정")
