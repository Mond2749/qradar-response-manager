from datetime import datetime, timezone
from dataclasses import dataclass, field

from sqlalchemy import select

from .catalog import policy_data, rule_data
from .models import Decision, ExceptionCondition, Extraction, LogSource, Offense, Policy, Service


@dataclass
class Classification:
    state: str
    reason: str = ""
    plans: list = field(default_factory=list)
    allowed: list = field(default_factory=list)
    service_id: int | None = None


def offense_timestamp(value):
    if type(value) in (int, float):
        return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.isoformat()
    raise ValueError("Offense 발생 시간을 확인하세요.")


def identifiers(items):
    if not isinstance(items, list):
        return []
    values = [item.get("id") if isinstance(item, dict) else item for item in items]
    values = [int(v) if isinstance(v, str) and v.isdecimal() and len(v) <= 10 else v for v in values]
    return list(dict.fromkeys(value for value in values if type(value) is int and 0 < value <= 2147483647))


def normalize(raw, rule_names=None, *, allow_mock_default=True):
    offense_id = raw.get("id")
    description = raw.get("description") or ""
    if type(offense_id) is not int or not 0 < offense_id <= 2147483647 or not isinstance(description, str):
        raise ValueError("Offense ID 또는 설명 형식을 확인하세요.")
    rule_names = rule_names or {}
    sources = raw.get("log_sources")
    if sources is None:
        sources = raw.get("logsource_ids") or raw.get("log_source_ids")
    source_ids = identifiers(sources)
    incomplete = not source_ids or not isinstance(sources, list) or any(not identifiers([item]) for item in sources)
    rules = []
    raw_rules = raw.get("rules") or []
    if not isinstance(raw_rules, list):
        raise ValueError("룰 목록 형식을 확인하세요.")
    for item in raw_rules:
        rule_id = item.get("id") if isinstance(item, dict) else item
        if type(rule_id) is not int or rule_id <= 0:
            if not allow_mock_default:
                raise ValueError("룰 식별자 형식을 확인하세요.")
            continue
        name = rule_names.get(rule_id)
        if not name and isinstance(item, dict):
            name = item.get("name")
        rules.append({
            "id": rule_id,
            "name": name if isinstance(name, str) and name else rule_names.get(rule_id, f"QRadar Rule #{rule_id}"),
            "source_id": item.get("source_id") if isinstance(item, dict) and type(item.get("source_id")) is int else None,
            "mock_default": bool(allow_mock_default and item.get("mock_default")) if isinstance(item, dict) else False,
        })
    if not rules and type(raw.get("rule_id")) is int and raw["rule_id"] > 0:
        rule_id = raw["rule_id"]
        rules.append({"id": rule_id, "name": rule_names.get(rule_id, f"QRadar Rule #{rule_id}"),
                      "source_id": None, "mock_default": False})
    return {
        "id": offense_id, "custom_action": raw.get("action"), "description": description,
        "start_time": offense_timestamp(raw.get("start_time")),
        "last_updated_time": raw.get("last_updated_time"),
        "last_persisted_time": raw.get("last_persisted_time"),
        "offense_source": raw.get("offense_source"), "offense_type": raw.get("offense_type"),
        "source_ip": raw.get("source_ip"), "rules": rules,
        "source_ids": sorted(source_ids), "incomplete_sources": incomplete,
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


def matches(policy, description):
    text = description.strip().casefold()
    if not policy.active or not policy.description_keywords or not text:
        return False
    if any(word.casefold() in text for word in policy.exclude_keywords):
        return False
    compare = all if policy.keyword_logic == "AND" else any
    return compare(text == word.casefold() if policy.keyword_mode == "exact" else word.casefold() in text
                   for word in policy.description_keywords)


def source_only_conditions(conditions):
    """Only an explicit source-only exception excludes an entire log source."""
    return {item.source_id for item in conditions
            if item.active and item.source_id and not (item.rule_id or item.rule_name or item.keyword)}


def by_description(db, event, allowed, summary="", manual=None, *, test=False):
    ids = event["source_ids"]
    # An explicitly excluded rule with a known source must not expand the query scope.
    if allowed and len(allowed) < len(event["rules"]):
        removed = {r["source_id"] for r in event["rules"] if r not in allowed}
        retained = {r["source_id"] for r in allowed}
        if None not in retained and None not in removed:
            ids = [sid for sid in ids if sid not in removed - retained]
    if not ids or event.get("incomplete_sources"):
        return Classification("검토 필요", "로그소스 정보 누락 · 관리자 확인", allowed=allowed)
    sources = [db.get(LogSource, sid) for sid in ids]
    systems = {s.service_id for s in sources if s and s.service_id}
    if len(systems) > 1:
        return Classification("검토 필요", "시스템 매핑 충돌", allowed=allowed)
    invalid = [sid for sid, source in zip(ids, sources) if not source or not source.service_id or not source.active]
    if invalid:
        return Classification("미분류", "미등록·미매핑 또는 비활성 로그소스 · ID " +
                              ", ".join(map(str, invalid)), allowed=allowed)
    system = db.get(Service, systems.pop())
    if not system.active:
        return Classification("비활성", "비활성 시스템", allowed=allowed, service_id=system.id)
    policies = [p for p in db.scalars(select(Policy).filter_by(service_id=system.id))
                if p.description_keywords]
    if manual:
        policy = db.get(Policy, manual)
        if not policy or not policy.active or policy.service_id != system.id:
            return Classification("재검토", "수동 분류와 현재 시스템 또는 정책 불일치", service_id=system.id)
    else:
        if not policies and not test:
            return None  # 기존 룰 전용 시스템
        candidates = [p for p in policies if matches(p, event["description"])]
        if not candidates:
            return Classification("미분류", "정책 미분류 · Description 불일치", allowed=allowed, service_id=system.id)
        if len(candidates) > 1:
            return Classification("검토 필요", "정책 매핑 충돌 · " + ", ".join(p.name for p in candidates),
                                  allowed=allowed, service_id=system.id)
        policy, = candidates
    config = policy_data(policy, db.get(Extraction, policy.id))
    # Only policy-selected business sources are queried. Unknown or cross-system
    # sources were rejected above unless an administrator explicitly excluded them.
    omitted = set(ids) - set(config["source_ids"]) if config["source_ids"] else set()
    if omitted:
        ids = [sid for sid in ids if sid not in omitted]
        sources = [source for source in sources if source.id in ids]
    if not ids:
        return Classification("검토 필요", "정책과 일치하는 업무 로그소스 없음", allowed=allowed, service_id=system.id)
    if omitted:
        summary = " / ".join(filter(None, (summary, "정책 조회 범위 외 ID " + ", ".join(map(str, sorted(omitted))))))
    pairs = [[r["id"], sid] for r in allowed for sid in ids if r["source_id"] in (None, sid)]
    if not event["rules"]:
        pairs = [[None, sid] for sid in ids]
    elif not test and not any(r.get("source_id") is not None for r in allowed):
        # QRadar REST rule lists often lack explicit row-to-rule links.
        # Only permit no rule attribution when all rules are allowed and no
        # explicit rule-level exclusion was applied; do not invent a rule ID.
        if len(allowed) == len(event["rules"]):
            pairs.extend([[None, sid] for sid in ids])
    plan = {**config, "service": system.name, "actions": list(dict.fromkeys(s.action for s in sources)),
            "sources": ids, "rules": [r["id"] for r in allowed], "pairs": pairs}
    if (config["source_ids"] and not set(ids) <= set(config["source_ids"])) or any(
            r["source_id"] is not None and r["source_id"] not in ids for r in allowed):
        return Classification("검토 필요", "정책 조회 범위와 로그소스 충돌", allowed=allowed, service_id=system.id)
    return Classification("분류 완료", summary, [plan], allowed, system.id)


def classify(db, event, manual=None):
    conditions = db.scalars(select(ExceptionCondition).filter_by(active=True).order_by(
        ExceptionCondition.rule_id.is_(None), ExceptionCondition.id)).all()
    # Preserve the original event/JSON in storage. Apply scope only to classification.
    ignored = source_only_conditions(conditions) & set(event["source_ids"])
    original = event
    if ignored and not event.get("incomplete_sources"):
        event = {**event, "source_ids": [sid for sid in event["source_ids"] if sid not in ignored]}
        if not event["source_ids"]:
            return Classification("제외", "명시적으로 제외된 로그소스만 포함")
    else:
        ignored = set()
    allowed, removed = [], []
    for rule in original["rules"]:
        reason = excluded_by(rule, event, conditions)
        if reason:
            removed.append(f'{rule["name"]} ({rule["id"]}) · {reason}')
        else:
            allowed.append(rule)
    summary = " / ".join(removed + (["명시적 제외 로그소스 ID " + ", ".join(map(str, sorted(ignored)))] if ignored else []))
    if removed and not allowed:
        return Classification("제외", summary)
    mapped = by_description(db, event, allowed, summary, manual)
    if mapped:
        return mapped
    if not allowed:
        return Classification("미분류", "룰 정보 없음")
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
        result = classify(db, offense.event, offense.manual_policy_id)
        if result.state == "제외":
            decision(db, offense, result.state, result.reason)
        elif offense.status == "제외" or (offense.status == "수집 완료" and result.reason != offense.reason):
            decision(db, offense, "재검토", "예외 변경 · 다음 수집 시 재판정")
