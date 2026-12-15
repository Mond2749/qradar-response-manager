# QRadar 수동 시험용 경로 참조

## HF9 애플리케이션 API

기본 경로는 /api/v1이다. 쓰기 요청은 세션과 X-QRM 헤더가 필요하다. 관리자 전용 rc2 아래에서 aql, policy-compare, draft-refresh 각각에 POST preview와 POST confirm을 순서대로 사용한다. 미리보기는 동일 사용자·설정에서 120초 내 한 번만 승인한다. GET offenses/{id}, POST retry, GET·PUT security, GET clock, GET audit-export, GET·PUT catalog-sync 및 excel-policy/{id}를 제공한다.

목록 수동 동기화는 POST sync/sources와 sync/rules다. GET·PUT reviews/{id}/excel-settings, POST reviews/batch-transition, reviews/export, reviews/batch-excel은 소명 버전을 확인한다. POST mail/{id}/approve의 manual_reason은 관리자 개별 승인용이다. 승인과 발송은 분리한다.

[IBM QRadar API 문서](https://ibmsecuritydocs.github.io/)의 20.0 예제를 대조해 정리했다. 현장 전달 기준은 7.5.0 UP14 및 REST API 27.0이다. 세부 응답은 현장 검증 대상이다. 아래는 인터넷 없이 읽을 수 있는 구현 요약이다. 공식 링크는 온라인 참고용이다.

| 요청 | 시험 시 확인할 값 |
| --- | --- |
| GET /api/help/versions | SEC 헤더, Version 생략. version과 removed 확인 |
| GET /api/siem/offenses | 진단은 최대 5건, 수집은 start_time 기간과 Range 페이지, sort=-start_time |
| GET /api/siem/offenses/{id} | rules, log_sources, offense_source, offense_type, start_time, last_updated_time |
| GET /api/config/event_sources/log_source_management/log_sources | fields=id,name 및 Range |
| GET /api/analytics/rules | fields=id,name 및 Range |
| POST /api/ariel/searches | 제한한 읽기 전용 query_expression, search_id |
| GET /api/ariel/searches/{id} | status가 COMPLETED인지 확인 |
| GET /api/ariel/searches/{id}/results | events와 필드 구조 확인 |
| POST /api/ariel/searches/{id} | 생성한 미완료 검색에만 status=CANCELED |
| DELETE /api/ariel/searches/{id} | 이번 요청이 생성한 임시 검색만 정리 |

버전 조회 후 해당 콘솔의 지원 Version을 설정한다. 401은 인증, 403은 권한, 404는 경로 또는 ID, 406은 지원 버전과 응답 형식, 422는 요청·AQL 형식, 429는 요청 빈도, 5xx는 서버 상태를 확인한다. 상세 설명과 IBM 공식 개별 링크는 [연동 안내](../docs/QRADAR_INTEGRATION.md)에 있다. Offense 종료나 정책 변경 권한은 사용하지 않는다.
