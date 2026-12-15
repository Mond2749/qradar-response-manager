from hashlib import sha256

from datetime import datetime, timezone

from sqlalchemy import select

from .aql import QueryError, checked_id, execute, field_value, row_scope, VERIFIED_SCOPE, POLICY_MODE, scope_matches_plan
from .classification import classify, decision, normalize, offense_timestamp
from .models import LogRow, Offense, Subject, Rule, Roster
from .roster import Directory


def identify(row, config):
    if VERIFIED_SCOPE in row:
        try:
            uid = checked_id(field_value(row, config["user_id_field"]))
            name = field_value(row, config["user_name_field"])
        except QueryError:
            return None
        if uid != row_scope(row).get("user_id") or not isinstance(name, str) or not name.strip():
            return None
        return uid, name.strip()
    uid = row.get(config["user_id_field"])
    name = row.get(config["user_name_field"])
    if not isinstance(uid, str) or not isinstance(name, str) or not uid.strip() or not name.strip():
        return None
    # Mock 원본에 포함된 기준 식별값과 다른 사람을 가리키는 설정은 보류한다.
    if row.get("user_id", uid) != uid or row.get("user_name", name) != name:
        return None
    return uid, name


async def extract(db, client, plan, event, stages=None, cached=None, checkpoint=None, stats=None):
    if stages is None:
        stages = {}
    if stats is None:
        stats = {}
    if cached is not None:
        ids, rows = set(cached["ids"]), cached["rows"]
        stats.update(cached.get("stats",{}))
    else:
        stages["Raw AQL"] = "진행"
        ids, rows = await fetch_raw(db, client, plan, event, stats)
        if checkpoint:
            checkpoint({"ids": sorted(ids), "rows": rows, "stats":stats})
    stages.update({"Raw AQL":"완료", "대상자 분리":"진행"})
    if not rows:
        stages.update({"Raw AQL":"결과 없음","대상자 분리":"대기"})
        return []
    validate_identity(plan, ids, rows)
    stages["대상자 분리"] = "완료"
    return rows


async def fetch_raw(db, client, plan, event, stats=None):
    if stats is None:
        stats = {}
    async def search(stage, user=None):
        return (await execute(db, client, plan, event, plan["sources"], plan["rules"], stage, user))["rows"]

    if plan["identity_mode"] == "field":
        field = plan["offense_field"]
        ids = {checked_id(event.get(field))}
    else:
        identities = await search("identity")
        ids = {checked_id(field_value(r, plan["user_id_field"])) for r in identities}
        if not ids:
            return ids, []
    rows = []
    if plan["query_mode"] == POLICY_MODE:
        if plan["identity_mode"] != "field" or len(ids)!=1:
            raise QueryError("정책 전체 조회는 Offense Source 단일 대상자 식별이 필요합니다.")
        uid = next(iter(ids))
        evidence = await execute(db,client,plan,event,plan["sources"],plan["rules"],"evidence",uid)
        if not evidence["rows"]:
            raise QueryError("정책 조건과 일치하는 Offense 근거 로그 없음 · 정책 조건과 조회 기간 확인")
        from datetime import datetime
        full = await execute(db,client,plan,event,plan["sources"],plan["rules"],"logs",uid,
                             datetime.fromisoformat(evidence["start"]),datetime.fromisoformat(evidence["end"]))
        if len(full["rows"]) < len(evidence["rows"]):
            raise QueryError("정책 전체 조회 건수가 Offense 근거 조회보다 적습니다. 다시 확인하세요.")
        # Do not compare on mutable CRE metadata; preserve selected original fields.
        from collections import Counter
        import json
        def fingerprints(items):
            return Counter(json.dumps({k:v for k,v in r.items() if k not in (VERIFIED_SCOPE,"offense_id","rule_id","policy_id","service_id")},sort_keys=True,ensure_ascii=False) for r in items)
        if fingerprints(evidence["rows"]) - fingerprints(full["rows"]):
            raise QueryError("정책 전체 조회에 Offense 근거 행이 누락됨 · 조회 범위 또는 결과 변경 확인")
        stats.update({"mode":POLICY_MODE,"offense_count":len(evidence["rows"]),"policy_count":len(full["rows"]),
                      "start":full["start"],"end":full["end"],
                      "period_mode":plan.get("aggregation",{}).get("period_mode","rolling")})
        return ids,full["rows"]
    if plan["query_mode"] == "user" or "{{user_id}}" in plan["aql"]:
        for uid in sorted(ids):
            subset = await search("logs", uid)
            if not subset:
                raise QueryError("대상자 상세 결과 없음")
            rows.extend(subset)
            if len(rows) > plan["max_rows"]:
                raise QueryError("최대 결과 건수 초과")
    else:
        rows = await search("logs")
    return ids, rows


def validate_identity(plan, ids, rows):
    names = {}
    for index, row in enumerate(rows, 1):
        identity = identify(row, plan)
        scope = row_scope(row)
        if not identity:
            raise QueryError(f"대상자 식별 오류 · {index}번째 행 · ID 필드 {plan['user_id_field']} / 이름 필드 {plan['user_name_field']} 확인")
        if identity[0] not in ids:
            raise QueryError(f"대상자 불일치 · {index}번째 행 · {plan['user_id_field']}")
        if not scope_matches_plan(row,plan):
            raise QueryError(f"정책 매핑 불일치 · {index}번째 행 · 로그소스/룰 범위 확인")
        uid, name = identity
        if names.setdefault(uid, name) != name:
            raise QueryError("동일 ID에 여러 이름이 존재합니다.")
    if rows and set(names) != ids:
        raise QueryError("대상자별 로그 누락")
    from .summary import validate_fields
    validate_fields(plan,"raw",rows)


def persist(db, offense, batches):
    directory = Directory(db)
    if not directory.id:
        # A blank validation DB must be able to create review cases before HR
        # integration. No invented employee data or email address.
        roster = Roster(columns={key:key for key in ("user_id","user_name","department","email")})
        db.add(roster)
        db.flush()
        directory = Directory(db)
    sequence = 0
    for plan, rows in batches:
        plan = plan.copy()
        summaries = plan.pop("_summaries", None)
        from collections import Counter
        counts = Counter(identify(row, plan)[0] for row in rows)
        subjects = {}
        for row in rows:
            uid, name = identify(row, plan)
            if uid not in subjects:
                config = plan if summaries is None else {**plan, "summary_result": summaries.get(uid, [])}
                config = {**config, "raw_count":counts[uid], "summary_count":len(config.get("summary_result", []))}
                subject = Subject(offense_id=offense.id, policy_id=plan["id"], config=config,
                                  user_id=uid, user_name=name)
                directory.apply(subject)
                db.add(subject)
                db.flush()
                subjects[uid] = subject.id
            sequence += 1
            db.add(LogRow(offense_id=offense.id, sequence=sequence, payload=row, user_id=uid,
                          user_name=name, subject_id=subjects[uid]))


def origin(options):
    if not options or options.mode == "mock":
        return "mock"
    return sha256(options.base_url.encode()).hexdigest()


def store_response(offense, raw, event, connection):
    if offense.origin and offense.origin != origin(connection):
        raise QueryError("같은 Offense ID가 다른 환경에 있습니다. DB를 분리하세요.")
    offense.origin = origin(connection)
    offense.raw_json = raw
    offense.description = event["description"]
    offense.logsource_ids = event["source_ids"]
    for name in ("offense_type", "offense_source", "status"):
        value = raw.get(name)
        setattr(offense, "qradar_status" if name == "status" else name,
                str(value) if type(value) in (int, str) else None)
    for name in ("first_persisted_time", "last_updated_time", "last_persisted_time", "close_time"):
        try:
            value = datetime.fromisoformat(offense_timestamp(raw.get(name)))
        except (ValueError, TypeError, OSError, OverflowError):
            value = None
        setattr(offense, name, value)


async def collect(db, client, extended=False, key=None, selected_events=None, *, stages=None, checkpoint=None):
    from .models import Control
    if stages is None:
        stages = {}
    if selected_events is None:
        result = await client.list_events()
        if result.state != "complete":
            raise ValueError("탐지 목록 조회 실패")
        event_rows = result.rows
    else:
        event_rows = selected_events
    registered_names = {row.id: row.name for row in db.scalars(select(Rule))}
    connection = getattr(client, "options", None)
    added = updated = skipped = 0
    for raw in event_rows:
        if key is not None and raw["id"] != key:
            continue
        if not extended and key is None and raw["id"] >= 8000:
            continue
        event = normalize(raw, registered_names,
                          allow_mock_default=connection is None or connection.mode == "mock")
        offense = db.get(Offense, event["id"])
        if offense and offense.origin and offense.origin != origin(connection):
            raise QueryError("다른 QRadar 환경의 Offense입니다.")
        if offense and key is None and offense.status == "수집 완료":
            skipped += 1
            continue
        if offense:
            timestamp = offense.detected_at
            event["start_time"] = (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)).isoformat()
        result = classify(db, event, offense.manual_policy_id if offense else None)
        if not offense:
            offense = Offense(id=event["id"], detected_at=datetime.fromisoformat(event["start_time"]),
                              rule_id=raw["rule_id"] if raw.get("rule_id") and db.get(Rule, raw["rule_id"]) else None,
                              status="수집", reason="", event=event)
            db.add(offense)
            db.flush()
            added += 1
        else:
            offense.event = event
            updated += 1
        store_response(offense, raw, event, connection)
        prior = db.scalars(select(Subject).filter_by(offense_id=offense.id)).all()
        if result.state != "분류 완료":
            if not prior and not offense.manual_policy_id:
                offense.service_id, offense.policy_id = result.service_id, None
                offense.snapshot = {}
            decision(db, offense, result.state, result.reason)
            continue
        if prior:
            # 정책과 룰 범위가 바뀐 과거 자료를 새 정책 소명에 재사용하지 않는다.
            old = {(p.policy_id, tuple(map(tuple, p.config.get("pairs", [])))) for p in prior}
            new = {(p["id"], tuple(map(tuple, p["pairs"]))) for p in result.plans}
            if old != new and not (all(not pairs for _, pairs in old) and
                                   {p.policy_id for p in prior} == {p["id"] for p in result.plans}
                                   and len(event["rules"]) == 1):
                decision(db, offense, "재검토", "과거 소명 건과 현재 정책 연결이 다릅니다.")
                continue
            if key is not None:
                try:
                    for plan in result.plans:
                        rows = await extract(db, client, plan, event)
                        expected = sorted((p.user_id, p.user_name) for p in prior if p.policy_id == plan["id"])
                        if sorted({identify(row, plan) for row in rows}) != expected:
                            raise QueryError("기존 대상자와 재조회 결과가 다릅니다.")
                except QueryError as exc:
                    decision(db, offense, "재검토", str(exc))
                    continue
            if offense.status != "수집 완료":
                directory = Directory(db)
                for subject in prior:
                    directory.apply(subject)
            if "classification" in offense.snapshot:
                offense.snapshot = {k: v for k, v in offense.snapshot.items() if k != "classification"}
            if not offense.snapshot.get("plans"):
                offense.snapshot = {**offense.snapshot, "plans": result.plans}
            decision(db, offense, "수집 완료", result.reason)
            skipped += 1
            updated -= 1
            continue
        if offense.status == "결과 없음" and key is None:
            skipped += 1
            updated -= 1
            continue
        systems = {plan["service_id"] for plan in result.plans}
        offense.service_id = next(iter(systems)) if len(systems) == 1 else None
        offense.policy_id = result.plans[0]["id"] if len(result.plans) == 1 else None
        offense.snapshot = {"plans": result.plans}
        stages["매핑"] = "완료"
        description_only = (connection is not None and connection.mode == "real" and not event["rules"]
                            and not raw.get("rules") and raw.get("rule_id") is None
                            and len(result.plans) == 1 and result.plans[0]["pairs"])
        if (not result.allowed and not description_only) or not all(plan["aql"].strip() for plan in result.plans):
            decision(db, offense, "분류 완료", "룰 또는 원본 AQL 미설정 · 로그 조회 보류")
            continue
        batches = []
        cache_key = f"aql:{offense.origin}:{offense.id}"
        cache = db.get(Control,cache_key) if checkpoint else None
        if checkpoint:
            if cache is None:
                cache = Control(key=cache_key, data={})
                db.add(cache)
            if (cache.data.get("plans") != result.plans or cache.data.get("revision") != 4
                    or cache.data.get("event") != event):
                cache.data = {"revision":4, "event":event, "plans":result.plans, "raw":{}, "summary":{}}
            offense.status = "조회 중"
            checkpoint()
        def save_part(kind, value):
            cache.data = {**cache.data, kind:{**cache.data[kind], str(plan["id"]):value}}
            checkpoint()
        try:
            for plan in result.plans:
                if plan.get("query_mode")==POLICY_MODE and len(result.plans)!=1:
                    raise QueryError("복수 정책 Offense에서는 정책 전체 조회를 지원하지 않습니다.")
                stats={}
                pid = str(plan["id"])
                rows = await extract(db, client, plan, event, stages,
                                     cache.data["raw"].get(pid) if cache else None,
                                     (lambda raw: save_part("raw",raw)) if cache else None, stats)
                if stats:
                    plan={**plan,"scope_stats":stats}
                if rows and plan.get("summary_aql"):
                    stages["Summary AQL"] = "진행"
                    from .summary import split_summary
                    try:
                        other_sources = {sid for other in result.plans if other["id"] != plan["id"]
                                         for sid in other["sources"]}
                        summaries = cache.data["summary"].get(pid) if cache else None
                        if summaries is None:
                            summaries = await split_summary(client, plan, event, rows, other_sources, strict=True)
                        from .summary import validate_fields
                        for items in summaries.values():
                            validate_fields(plan,"summary",items)
                            if not items or any(not set(plan.get("summary_fields",[]))<=item.keys() for item in items):
                                raise QueryError("대상자 Summary 행 또는 선택 열 누락")
                        stages["Summary AQL"] = "완료"
                        if cache:
                            save_part("summary", summaries)
                    except QueryError as exc:
                        stages["Summary AQL"] = "실패"
                        summaries = {}
                        plan = {**plan,"summary_error":str(exc)}
                    plan = {**plan, "_summaries": summaries}
                batches.append((plan, rows))
        except QueryError as exc:
            from . import diagnostics as log
            reason = str(exc)
            log.event("workflow",log.query_outcome(reason),"ERROR",policy_id=plan.get("id"))
            state = reason if reason in ("조회 실패", "시간 초과", "식별 오류") else "검토 필요"
            if any(value in reason for value in (
                "인증 실패", "권한 부족", "요청 한도 초과", "QRadar 서버 오류", "HTTP 요청 거부",
                "연결 시간 초과", "연결 실패", "인증서", "검색 정리 실패", "검색 취소 실패",
            )):
                state = "조회 실패"
            decision(db, offense, state, reason)
            continue
        if not all(rows for _, rows in batches):
            decision(db, offense, "결과 없음", "원본 로그가 없습니다.")
            continue
        if not any(plan.get("summary_aql") for plan, _ in batches):
            stages["Summary AQL"] = "미설정"
        stages["소명 생성"] = "진행"
        persist(db, offense, batches)
        db.flush()
        if cache:
            db.delete(cache)
        stages["소명 생성"] = "완료"
        decision(db, offense, "수집 완료", result.reason)
    return {"added": added, "reviewed": updated, "skipped": skipped}
