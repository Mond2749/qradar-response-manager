# STEP 3 · Mock QRadar와 탐지 정책 관리

[실행 방법](../README.md)과 [로컬 API 문서](http://127.0.0.1:8000/docs)에서 요청 형식과 접속 주소를 확인할 수 있다. 모든 경로는 애플리케이션의 `/api/v1` 아래에 있다. 이 버전 번호는 이 프로젝트에만 적용한다.

## 정책 설정과 시연

**업무 시스템 관리**에서 시스템을 추가하고 **로그소스 관리**에서 ID, 행위 유형과 시스템을 연결한다. **QRadar 룰 매핑**에서 룰을 등록한다. **탐지 정책 관리**에서 시스템과 소명내역을 정하고 관련 소스와 룰을 Ctrl 키로 복수 선택한다. 직접 지정과 키워드 후보는 구분한다. 정책에 선택된 소스가 없거나 시스템이 다르면 자동으로 허용하지 않는다.

**탐지 현황**에서 통합 시연 21건을 선택하고 수집한다. 조건을 바꾼 뒤 재수집하면 이미 등록된 Offense를 다시 판정한다. 소명 건이 있는 경우 기존 자료를 덮어쓰지 않는다. 상세의 **정책 AQL 실행**은 원본 대상자를 다시 확인하고 실행 이력을 남긴다. 별도 검토가 필요한 기존 건의 자동 교체는 지원하지 않는다.

| Offense | 초기 시연 상태와 확인할 사항 |
| --- | --- |
| 7001~7005 | 기존 5건. 복수 대상자, 미매핑, 키워드 충돌, 조회 실패, 빈 결과. 담당자의 직접 매핑에 따라 상태가 달라질 수 있다. |
| 8001, 8002 | 가상포털 고객조회 소스 1의 서로 다른 정책. 8001은 Offense 인덱스와 사용자 유형을 확인한다. |
| 8003~8005 | 가상포털 다운로드, 가상모바일 고객조회와 다운로드. 8004는 대상자 AQL과 사용자 조건을 함께 시험한다. |
| 8006, 8007 | 동일 사용자 복수 정책, 여러 룰과 소스. 대상자 이름을 눌러 정책별 로그를 비교한다. |
| 8008, 8009 | 미분류 소스와 시스템 충돌 |
| 8010, 8011 | 시간 초과와 다른 사용자 행 혼입. 결과를 소명 건으로 저장하지 않는다. |
| 8012 | 미등록 사용자 정의 룰. 직접 등록 또는 Mock 동기화 후 정책 연결 가능 |
| 8013, 8014 | 가상 기본 Notification과 기본 Offense. 제외 이력에서만 표시 |
| 8015, 8016 | 기본 룰과 업무 룰의 혼합, 기본 룰과 미등록 룰의 혼합. 각각 업무 룰만 처리하거나 미분류로 보류 |

## 예외 판정

- 활성 상태인 예외만 적용한다. 한 행의 조건은 모두 만족해야 하고 여러 행 중 Rule ID 지정 조건을 먼저 적용한다. 같은 우선순위에서는 등록 ID 순이다. 룰 이름은 대소문자를 무시한 전체 일치, 키워드는 부분 일치다. 혼합 건에서는 다른 룰의 이름 때문에 업무 룰까지 제외하지 않도록 개별 룰 이름을 검사한다.
- 시연 원천의 `mock_default`는 테스트 전용이다. 실제 기본 탐지의 ID와 이름, 룰과 로그소스를 연결하는 근거는 운영 환경에서 확인해야 한다. 운영 조건은 초기 등록하지 않는다.
- 모든 룰이 제외되면 자동 AQL, 명단 매핑과 소명 생성을 중단한다. 예외 설정을 변경하면 기존 데이터는 보존하고 제외 범위의 접근을 차단한다. 해제한 건은 재수집 후 다시 판정한다. 제외 이력은 Offense 상세에서 확인한다.

## AQL 시험 범위

1. 대상자 추출 방식을 선택한다. Offense 필드는 가상 사용자 인덱스의 `offense_source`를 사용할 수 있다. 이벤트 방식은 Offense 범위의 조회를 사용한다. 사용자 정의 방식은 대상자 추출 AQL을 사용한다. 사용자 ID와 이름 필드에 대응하는 값을 검증한다.
2. 원본 로그 AQL은 Offense, 사용자, 사용자 정의 방식을 지원한다. 예를 들어 정책의 로그소스 3과 가상 Offense 8004에서 다음 문장을 사용한다.

```sql
SELECT * FROM events WHERE logsourceid IN ({{logsource_ids}}) AND "user_id" = '{{user_id}}' START '{{start_time}}' STOP '{{end_time}}'
```

3. 사용자 `demo-a`로 변수 미리보기와 Mock 실행을 누른다. 결과 열을 체크해 추출 필드를 바꾸고 저장한다. 기간을 생략하면 탐지 발생 시각을 종료로 삼아 설정한 분만큼 이전부터 조회한다. 치환 시간은 UTC, 화면 날짜 필터는 KST다.
4. 허용 범위는 단일 SELECT, FROM events, AND로 연결한 INOFFENSE({{offense_id}}), 사용자 필드 일치, logsourceid 일치 또는 IN, sourceip 일치, 마지막 START/STOP 변수다. 단일·복수 소스 변수는 각각 `{{logsource_id}}`, `{{logsource_ids}}`다. 출발지 변수 `{{source_ip}}`는 IP 형식을 확인한다. 사용자 ID는 영문·숫자 및 `_@.-` 1~128자로 제한한다. 허용되지 않은 문자를 거부하고 값은 정해진 위치에만 넣는다.
5. 정책별 최대 10,080분, 검색당 최대 10,000행, 타임아웃 120초 이내로 설정한다. 페이지를 끝까지 확인하며 초과 결과 일부를 정상으로 승인하지 않는다. 실행 상태와 오류는 이력에 남긴다.
6. Mock은 원천의 가상 룰·소스 쌍, 기간, 요청 대상자 범위를 재현한다. 실제 AQL 엔진이 아니므로 SELECT 열 투영, AS 별칭, DISTINCT, 함수와 임의 SQL의 의미를 실행하지 않는다. 테스트 응답은 가상 원본 필드를 제공한다. 단일 가상 출발지 IP만 사용한다. 실제 API 연동 전 [IBM Offense 목록 문서](https://ibmsecuritydocs.github.io/qradar_api_14.0/14.0--siem-offenses-GET.html)와 해당 운영 버전에서 별도로 확인한다.

## 업무 API

| 경로 | 메서드 | 동작 |
| --- | --- | --- |
| `/log-sources`, `/log-sources/{key}` | GET, POST, PUT | 소스 목록 조회, 등록, 변경 |
| `/exceptions`, `/exceptions/{key}` | GET, POST, PUT, DELETE | 탐지 예외 목록, 등록, 변경 및 삭제 |
| `/rules/{key}` | PUT | 룰 이름, 유형, 설명 및 사용 상태 변경 |
| `/sync/{kind}` | POST | rules 또는 sources 신규 항목만 동기화 |
| `/aql/{operation}` | POST | preview 또는 test. policy, offense_id 및 선택적으로 user_id, start, end, stage를 전달 |
| `/aql-history` | GET | 최근 100건 또는 offense_id별 검색 이력 |
| `/offenses/{key}/run` | POST | 정책 재판정 및 조회 |
| `/health` | GET | 프로세스 응답 확인 |
| `/services` | GET, POST | 서비스와 등록 정책·매핑 룰 개수 조회, 서비스 등록 |
| `/services/{key}` | PUT, DELETE | 이름·활성 상태 수정, 연결 정책이나 처리 이력이 없을 때 삭제 |
| `/policies` | GET, POST | 정책과 추출 설정 조회, 등록 |
| `/policies/{key}` | PUT, DELETE | 정책 전체 수정, 직접 매핑과 이력이 없을 때 삭제 |
| `/rules` | GET, POST | 직접 등록 및 키워드 후보 조회 |
| `/rules/{key}/mapping` | PUT | `policy_id`로 지정, null이면 직접 지정 해제 후 키워드 재판단 |
| `/offenses/collect` | POST | 기본 5건 또는 ?extended=true로 전체 수집. 신규, 재검토, 기존 유지 건수를 반환 |
| `/offenses` | GET | KST 기준 날짜 범위 `start`, `end`와 `offense_id`, `user_id`, `source_id`, `service_id`, `policy_id`, `status` 필터 |
| `/offenses/{key}` | GET | 수집 당시 분류, 전체 원본 로그와 대상자 목록 |
| `/subjects` | GET | 대상자별 탐지 행 수와 수신자 매핑 상태 |
| `/offenses/{offense_id}/subjects/{key}` | GET | 해당 Offense의 특정 대상자만 검증하고 상세 로그 반환 |
| `/employees` | GET | 현재 명단과 검증 결과 |
| `/employees/preview` | POST | multipart의 `file`, 선택적 `sheet`에 대해 열 제목, 시트 목록과 첫 3개 데이터 행 표시 |
| `/employees/import` | POST | 같은 파일과 시트에 `user_id`, `user_name`, `email`에 해당하는 열 이름을 지정해 새 버전 적용 |

서비스와 정책 수정은 PUT으로 전체 설정을 보낸다. 정책의 `fields`는 상세 표의 기본 표시 열이다. `user_id_field`와 `user_name_field`는 대상자 식별에 사용한다. `aggregation`은 JSON 객체로 저장한다. 메일과 Excel 템플릿 참조는 선택적 문자열이다. 실제 양식 연결과 집계 실행은 후속 작업이다.

## Mock 전용 API

[IBM의 API 영역 안내](https://www.ibm.com/docs/en/qradar-on-cloud?topic=api-accessing-interactive-documentation-page)와 [Ariel 검색 결과 경로](https://ibmsecuritydocs.github.io/qradar_api_14.0/14.0--ariel-searches-search_id-results-GET.html)를 참고했다. 아래 요청과 응답, 상태 전이는 프로젝트의 합성 시나리오다. 실제 QRadar와 통신하지 않고 AQL을 실행하지 않는다.

| 경로 | 메서드 | 동작 |
| --- | --- | --- |
| `/mock/log_sources` | GET | 가상 로그소스 목록 |
| `/mock/siem/offenses` | GET | 가상 Offense 목록. `?simulate_error=true`이면 HTTP 503 |
| `/mock/siem/offenses/{key}` | GET | 가상 Offense 상세 |
| `/mock/analytics/rules` | GET | Mock 원천 룰 목록. 웹에서 직접 등록한 내부 룰은 `/rules`에서 확인 |
| `/mock/analytics/rules/{key}` | GET | 원천 룰 상세 |
| `/mock/ariel/searches` | POST | JSON 본문 예시 `{"offense_id":7001,"aql":""}`. HTTP 202와 검색 ID 반환 |
| `/mock/ariel/searches/{key}` | GET | 검색 ID로 조회. 첫 확인은 RUNNING, 두 번째부터 COMPLETED, ERROR 또는 TIMEOUT |
| `/mock/ariel/searches/{key}/results` | GET | 완료 전 409, #7004는 실패 502, #7005는 빈 결과, 정상 건은 events 배열 |

검색 ID는 프로세스 메모리에 최근 256건만 저장하므로 재시작 시 만료된다. 수집된 Offense와 로그는 PostgreSQL에 별도로 저장된다. Mock 클라이언트는 고정 시연 세트와 빈 세트, 웹에서 만든 가상 탐지를 지원한다. [STEP 3-1 수동 연결 시험](QRADAR_INTEGRATION.md)은 별도 경로로 실행한다.

**탐지 현황 → 가상 탐지 생성**에서 미사용 Offense ID, 등록한 룰과 로그소스를 선택하면 `POST /offenses/scenario`가 합성 이벤트 2건을 만든다. 해당 시스템의 활성 정책과 필드 설정, 예외, 대상자 식별 규칙을 그대로 적용한다. 재사용한 Offense ID는 거절한다. 실제 로그는 입력하지 않는다.

## 데이터베이스와 처리 기준

| 실제 테이블 | 설계상 역할과 보존 방식 |
| --- | --- |
| `service`, `policy`, `extraction` | 서비스 아래 정책, 정책당 추출 설정 한 건. 수집 당시 정책과 서비스명은 Offense에 복사해 보존 |
| `qradar_rule`, `rule_mapping` | 룰 원본 ID와 직접 지정 또는 키워드 후보. 룰·정책 조합 중복 금지 |
| `offense` | Mock 이벤트 하나를 탐지 건 하나로 취급. Offense ID를 기본 키로 사용 |
| `log_row` | Offense 안에서 행 순번이 유일하다. 원본 값, 식별값과 대상자 연결을 보존 |
| `roster_import`, `employee` | 명단 버전 및 열 매핑과 임직원 행. 새 버전 적용 시 이전 명단 유지 |
| `subject_case` | Offense, 사용자 ID, 정책 ID 조합별 대상자. 명단 버전과 현재 매핑 결과를 저장 |

- Compose는 기존 `pgdata` 볼륨을 사용한다. 시작 시 Alembic을 적용하고 최초 명단이 없을 때만 시연 설정과 명단을 넣는다. 통합 버전 최초 실행 시 기본 가상 시스템 표시명을 한국어로 바꾸고 기존 시연 정책에 소스 연결을 보완한다.
- 직접 지정을 우선한다. 그 외에는 활성 정책의 키워드 중 하나가 룰 이름에 포함되는지 대소문자를 무시하고 검사한다. 후보가 여러 개면 검토가 필요하다. 직접 지정은 서비스와 정책이 비활성화되어도 보존하되 수집을 보류한다.
- 수집과 명단·설정 변경은 PostgreSQL 트랜잭션 잠금으로 직렬화한다. 기존 소명 자료와 빈 결과는 재수집 시 보존한다. 미매핑, 검토 필요, 비활성, 조회 실패 건은 다시 판단한다. 완료된 건을 새 정책으로 다시 처리하는 기능은 없다.
- 시연 로그에서 ID와 이름을 나타내는 필드는 각각 `user_id`와 `user_name`이며 `account`와 `display`도 같은 값을 제공한다. 설정값이 원본의 기준 식별값과 다르거나 누락되면 행을 배정하지 않는다. 대상자 상세에서 소속, 원본 식별값을 다시 검증한다.
- 명단은 사용자 ID가 유일하고 이름이 일치하며 이메일이 유효하고 유일할 때만 확정한다. 이름만 일치하면 미매핑으로 남긴다. 파일은 5MB, 압축 해제 후 30MB, 100열, 데이터 10,000행 이내의 수식 없는 .xlsx를 지원한다. 제목 중복, 식별값 누락은 적용을 거부한다. 이메일 누락, 형식 오류와 중복은 해당 행을 표시하고 주소 확정을 막는다.
- 이 기준은 시연용이다. [운영 기준 D01~D11](REQUIREMENTS.md#decisions)은 별도 결정이 필요하다. 실제 개인정보나 운영 자료를 입력하지 않는다.

<a id="progress"></a>
## STEP 3-1 · 소명 진행 관리

담당자가 **소명 처리**에서 대상자 이름이나 상태를 눌러 드롭다운으로 변경한다. 최초 상태는 **소명 대기**다. 메일 발송 여부와 수신자 매핑 결과에 관계없이 소명 대기, 소명 진행 중, 회신 완료, 검토 중, 소명 완료, 재소명 요청, 소명 제외 중에서 직접 선택한다. 발송만으로 완료 처리하지 않는다. 탐지 예외와 담당자의 소명 제외는 서로 별개다.

- 소명 완료로 변경한 서버 시각을 완료일로 기록한다. 완료 상태에서 검토 의견만 고치면 완료일이 유지된다. 재오픈 버튼은 소명 진행 중을 선택하고 저장할 때 반영된다. 완료에서 벗어나면 현재 완료일을 비우고 과거 완료 이력은 보존한다.
- 제외 시 공백을 제외한 사유가 필요하다. 제외를 해제하면 현재 사유를 비우고 변경 이력에 기존 사유를 남긴다. 일반 변경 사유 입력은 선택 사항이다.
- 일괄 변경은 현재 목록에서 선택한 건에 상태와 사유만 공통 적용한다. 소명 내용과 담당자 검토 의견은 개별적으로 보존한다. 한 건이라도 이미 변경되었거나 대상에서 벗어났으면 모두 취소한다. 목록을 새로고침하고 다시 검토한다.
- 소명 건의 범위는 기존 소명 처리 화면과 같은 탐지 상태 **수집 완료**다. 이후 탐지 예외 또는 재검토가 되면 소명 건과 이력을 보존하고 업무 조회와 편집에서 숨긴다. 같은 범위로 복귀해도 담당자 입력값을 유지한다.
- 전체 건수는 Offense ID, User ID, 정책 ID 조합별 건수이며 소명 제외를 포함한다. 미완료는 전체에서 소명 완료와 소명 제외를 뺀 건수다. 완료율은 소명 완료 ÷ (전체 − 소명 제외) × 100으로 소수점 첫째 자리까지 표시한다. 분모가 0이면 0%로 표시한다.

| 로컬 API | 역할 |
| --- | --- |
| GET `/api/v1/subjects` | `q`로 Offense ID·사용자 ID·이름·상태 검색. `progress`로 7개 상태 또는 미완료 조회. `service_id`, `policy_id`, `start`, `end`로 추가 필터링. 날짜는 한국 시간 탐지일 양끝 포함 |
| GET `/api/v1/offenses/{offense_id}/subjects/{id}` | 대상자 로그와 현재 소명 내용·의견·완료일·제외 사유 확인 |
| PATCH `/api/v1/subjects/progress` | `targets` 배열에 대상자 건의 `id`와 현재 `progress_version`을 `version`으로 전달한다. `progress`, `reason`을 지정하고 개별 변경 시 `review_comment`, `response_text`를 추가할 수 있다. |
| GET `/api/v1/subjects/history` | 최신순 변경 이력. `subject_id`를 지정하면 해당 건의 이력과 당시 소명 내용도 제공한다. |
| GET `/api/v1/subjects/stats` | 전체 기간 소명 상태별 건수, 미완료, 완료율 |

상태와 내용이 모두 같으면 이력을 추가하지 않는다. 내용만 수정한 경우 전후 상태를 동일하게 저장한다. 변경 담당자는 인증 도입 전까지 서버가 지정하는 **로컬 담당자**다. 실명이나 운영 로그를 의견란에 입력하지 않는다.
