# 데이터베이스 설계

HF1~9로 인한 스키마 변경은 없다. 기존 제어 레코드에 보안 정책·목록 예약·최근 동기화를, 대상자 설정과 검토 JSON에 조회 통계·건별 열·갱신 전후 해시를 기록한다. Dispatch 스냅샷에는 Message-ID와 수동 주소 확인 근거가 포함된다. 갱신 전 원본 복구는 백업이 필요하며 기존 승인본은 취소 후 재승인한다. 발송 이력은 소급 변경하지 않는다.

## v1.0.0-rc.2-hotfix.9

Alembic head f101ace11a01. subject_case의 review JSON은 검토 버전, 연결 관계, 개인별 초안과 회차별 변경 이력을 관리한다. mail_dispatch는 대상 키·승인 버전 고유 제약, 승인 스냅샷과 BYTEA 첨부, 결과를 보존한다. DB 덤프 하나에 첨부도 포함된다.

rc_control은 계정별 salt와 scrypt 해시, 정책 변경 버전, 보존 기준, 마지막 완료 구간과 예약 상태를 저장한다. rc_audit에는 관리 API의 변경 시도 시각·계정·경로·결과를 남긴다. PostgreSQL 트리거가 일반 UPDATE·DELETE·TRUNCATE를 거부한다. DB 소유자의 우회까지 막는 외부 불변 저장소는 별도 과제다.

## 이전 단계 기록

이 문서는 전체 단계의 **논리 모델 제안**이다. STEP 3에서 실제로 적용한 [초기 마이그레이션](../backend/migrations/versions/79f06bde98f4_mock_collection_and_policy_management.py)과 [현재 테이블 및 논리 모델 대응 관계](STEP3.md)를 함께 참고한다. 승인과 발송 관련 엔터티는 후속 구현 대상이다.

## STEP 6 Offense 보존

Alembic d630fb5182aa는 offense.raw_json과 logsource_ids를 PostgreSQL JSONB로 저장한다. detected_at은 start_time 기준이다. description, offense_type, offense_source, qradar_status 및 first_persisted_time, last_updated_time, last_persisted_time, close_time을 별도 관리한다. 원본이 없던 기존 행은 정규화 값만 이관한다. 재수집하면 같은 ID의 최근 상세 원본을 유지한다. origin은 신규 수집의 Mock 구분 또는 콘솔 주소 해시다. 여러 인스턴스를 한 DB에서 관리하지 않는다.

manual_policy_id는 담당자가 지정한 정책이며 변경 전후와 사유를 offense_decision에 남긴다. 기존 subject_case와 log_row는 재분류로 이관하지 않는다. 시스템의 하위 정책에는 Description 키워드·제외·비교 방식, 추출 설정에는 summary_aql 및 summary_fields를 추가한다. 로그소스의 source_type과 행위 유형은 별도 관리한다.

## STEP 3-1 추가 스키마

[필드 매핑 마이그레이션](../backend/migrations/versions/c25f4463ebdc_field_mapping.py)은 `extraction.field_mapping` JSON 열을 추가한다. 기존 행의 기본값은 빈 객체다. 사용자 ID와 이름은 기존 전용 열을 사용한다. [연동 시험](QRADAR_INTEGRATION.md)의 토큰·CA, 응답 본문과 검색 이력은 저장하지 않는다. 선택한 신규 카탈로그만 기존 룰·로그소스 테이블에 추가한다.

### 소명 진행 상태와 이력

[진행 상태 마이그레이션](../backend/migrations/versions/9f72d43c315a_subject_progress.py)은 기존 `subject_case`의 `(offense_id, user_id, policy_id)` 고유 키를 그대로 사용한다. 기존 행에도 소명 대기와 버전 0을 부여하고 과거에 담당자가 변경한 것처럼 이력을 만들지 않는다.

| 저장 위치 | 내용 |
| --- | --- |
| `offense.status` | 탐지 수집·분류 결과 |
| `subject_case.status` | 이메일 매핑 판정 |
| `subject_case.progress`, `progress_version` | 7개 소명 진행 상태 중 하나와 수정 충돌 검사용 버전 |
| `completed_at`, `exclusion_reason` | 시간대 포함 완료 시각과 현재 제외 사유. DB에서 완료 시각과 상태의 일치, 제외 사유 필수 조건을 검사한다. |
| `review_comment`, `response_text` | 개별 담당자 검토 의견과 소명 내용 |
| `subject_progress_history` | 대상자 건 FK, 버전, 전후 상태, 변경 시각·담당자·사유, 당시 검토 의견·소명 내용·제외 사유. 건과 버전 조합에 유일성 제약을 둔다. |

현재 상태와 변경 내역은 하나의 트랜잭션으로 반영한다. 대상자 건을 삭제하거나 재생성하지 않는다. 향후 발송 이력은 독립 관리한다.

## STEP 3 추가 스키마

[통합 마이그레이션](../backend/migrations/versions/3220cdc9ff1c_integrated.py)은 기존 소명 건의 정책 ID와 수집 당시 설정을 먼저 채운 뒤 고유 키를 변경한다. 같은 Offense와 사용자에 중복된 기존 정책 건이 있다면 자동으로 지우거나 합치지 않는다. 적용 전 데이터를 검토한다.

- `service`가 업무 시스템이다. `log_source`는 외부 ID를 키로 사용하고 `policy_source`는 정책과 소스의 다대다 관계를 관리한다.
- `offense.event`는 복수 룰·소스와 관련 시각의 정규화 기록이다. 미등록 ID도 보존하기 위해 원천 연결은 JSON으로 저장한다. `snapshot.plans`에 확정한 정책별 룰·소스 조합과 조회 설정을 기록한다.
- `subject_case`의 고유 키는 (offense_id, user_id, policy_id)다. 이름은 검증 대상이다. `config`는 해당 정책의 수집 시점 설정이다. `log_row`와의 복합 외래 키를 유지한다.
- `exception_condition`은 운영자가 입력하는 제외 조건, `offense_decision`은 사유와 상태 변경 기록이다. 조건 삭제 후에도 과거 판정 사유는 유지한다.
- `aql_execution`은 단계, 시각, 정책·사용자·Offense ID, 치환한 쿼리, 결과 수, 시간, 오류 상태를 저장한다. 수집 전 시험도 기록할 수 있도록 Offense와 정책 ID를 외래 키로 강제하지 않는다.
- `demo_version`은 초기화 중복을 방지한다. 기존 시연 시스템의 영문 이름은 최초 통합 시 한국어 이름으로 이관한다. 메일·요약·Excel 참조는 독립 선택값이며 실제 양식 엔터티는 후속 단계다.

## 핵심 관계

```mermaid
erDiagram
    SERVICE ||--o{ POLICY : contains
    POLICY ||--o{ POLICY_VERSION : versions
    QRADAR_RULE ||--o{ RULE_MAPPING : maps
    POLICY ||--o{ RULE_MAPPING : candidates
    POLICY_VERSION ||--o{ LOG_QUERY : configures
    DETECTION_CASE ||--o{ LOG_QUERY : queries
    LOG_QUERY ||--o{ LOG_ROW : returns
    DETECTION_CASE ||--o{ SUBJECT_CASE : separates
    SUBJECT_CASE o|--o{ LOG_ROW : assigned
    SUBJECT_CASE ||--o{ DRAFT_VERSION : drafts
    DRAFT_VERSION ||--o{ ATTACHMENT : includes
    DRAFT_VERSION ||--o{ APPROVAL : records
    APPROVAL ||--o{ DISPATCH : authorizes
    DISPATCH ||--o{ DELIVERY_ATTEMPT : attempts
    SUBJECT_CASE ||--o{ RESPONSE_EVENT : tracks
```

그림은 주요 연결만 나타낸다. 룰 매핑 후보 수와 실제 적용할 정책 수는 구분한다. 후보를 여러 개 저장할 수 있어도 자동 적용 범위는 D06 확정 후 결정한다.

## 논리 엔터티

### 설정과 버전

| 엔터티 | 보관할 정보와 관계 |
| --- | --- |
| `service`, `policy` | 서비스와 소속 정책의 이름, 사용 상태, 식별자 |
| `policy_version` | 정책별 AQL, 필드 매핑, 집계 조건, 적용할 메일·요약·Excel 템플릿 버전 참조 |
| `qradar_rule`, `rule_mapping` | QRadar 룰 식별 정보, 대상 정책, 직접 지정 또는 키워드 매핑의 근거와 확정 여부 |
| `template`, `template_version` | 템플릿 종류, 버전, 내용 또는 양식 파일 참조. 세 종류를 독립적으로 개정 |
| `roster_import`, `roster_entry` | 명단 업로드 단위, 열 매핑, 검증 결과, 매핑에 필요한 가상 식별값과 이메일 |

참조 중인 설정을 삭제해도 이력의 의미가 바뀌지 않도록 사용 중단과 과거 버전 보존을 제안한다. 원본 파일 저장 여부와 보존 기간은 D09에 따른다.

### 탐지와 대상자 분리

| 엔터티 | 보관할 정보와 관계 |
| --- | --- |
| `detection_event`, `detection_case` | 수집 출처, 이벤트 식별 정보, 룰과 탐지 시각, 처리할 탐지 건 및 분류 상태. 이벤트 묶음 관계는 D06에서 확정 |
| `log_query` | 탐지 건, 정책 버전, 조회 조건, 진행 결과, 완료 여부와 오류 유형 |
| `log_row` | 조회 식별자, 원본 행의 출처, 필요한 추출값, 배정된 대상자 건 또는 격리 사유 |
| `subject_case` | 탐지 건 안에서 대상자를 구분하는 내부 식별자, 식별 근거, 처리 상태 |
| `recipient_match` | 대상자 건, 명단 버전과 대응 행, 매핑 결과와 실패 사유. 확정할 수 없으면 선택 행은 비워 둠 |

대상자 건의 내부 키와 원본의 `user_id`, `user_name`은 구분한다. 이름이나 이메일에 전역 고유 제약을 두지 않는다. 한 조회에서 얻은 행은 미배정이거나 같은 탐지 건의 한 대상자에게만 배정한다. 식별 규칙과 중복 로그 판단은 D04, D05에서 정한다.

### 검토, 발송, 소명

| 엔터티 | 보관할 정보와 관계 |
| --- | --- |
| `draft_version` | 대상자 건, 버전 번호, 정책·템플릿·매핑 근거, 요약 결과, 수신자, 제목, 렌더링된 본문, 검증 결과, 작성자와 시각 |
| `draft_source` | 초안 버전과 사용한 로그 행의 연결. 요약과 상세자료의 근거 대조에 사용 |
| `attachment` | 초안 버전, 파일명, 파일 내용 또는 불변 저장 위치, 크기, 내용 해시 |
| `approval` | 승인 대상 버전, 승인자, 승인 시각, 무효화 시각과 사유 |
| `dispatch` | 승인 참조, 업무상 중복 방지 키, 전송에 사용한 수신자·제목·본문과 첨부파일 보존본 참조, 처리 상태 |
| `delivery_attempt` | 발송 건, 시도 순서, 시작·종료 시각, 결과, 전송 시스템 참조값이 있으면 해당 값, 실패 유형 |
| `response_event` | 대상자 건, 관련 발송 건, 소명 처리 내역, 처리자와 시각. 접수 방식과 상태 종류는 미정 |
| `audit_event` | 처리 주체, 작업 종류, 대상과 버전, 처리 시각, 결과, 변경 사유. 일반 진단 로그와 별개로 관리 |

## 무결성 원칙

| 보호 대상 | 구현 시 제안하는 제약과 검증 |
| --- | --- |
| 대상자 경계 | 탐지 건과 대상자 건을 함께 참조하는 복합 외래 키 등으로 다른 건의 행 연결을 거부한다. 초안 근거 행과 첨부자료의 소속도 같은 방식으로 검증한다. |
| 초안 버전 | 대상자 건 안에서 버전 번호를 유일하게 한다. 수정 시 새 버전을 만들고 현재 버전 변경과 이전 승인 무효화를 함께 처리한다. |
| 승인과 전송 | 승인에서 초안 버전을 역추적할 수 있게 한다. 전송 시작 시 현재 버전, 유효 승인, 검증 상태, 파일 해시를 다시 확인한다. |
| 중복 방지 | 같은 발송 요청의 재제출과 업무상 같은 소명 요청의 재생성을 구분한다. 요청 식별자와 D07에서 정할 업무 키에 각각 유일성을 적용한다. 초안 버전 변경만으로 중복 제한이 풀리지 않게 한다. |
| 발송본 | 전송 전에 내용을 고정하고 성공 여부는 시도 기록에 남긴다. 변경 가능한 파일 경로나 해시만으로 보존을 대체하지 않는다. 이력에서 당시 파일 자체를 조회할 수 있어야 한다. |
| 이력 | 발송과 소명 상태를 분리한다. 과거 발송 건에 연결된 설정, 파일, 승인 기록이 설정 삭제로 연쇄 삭제되지 않게 한다. |

## 영속화 전 확인할 사항

- [D03~D06](REQUIREMENTS.md#decisions)에 따라 원본 필드, 집계 근거, 식별 키와 이벤트 관계를 정한다.
- D07과 D08에 따라 발송 중복 제약, 시도 재개 조건, 승인 주체 식별 방식을 정한다.
- D09에 따라 파일 보관 위치, 접근 제어, 보존·파기 절차를 정한다. 외부 파일 저장소를 선택하면 파일 저장과 DB 기록 중 한쪽만 성공한 경우의 복구 절차도 설계한다.
- SQLAlchemy 모델과 Alembic 마이그레이션을 도입할 때 빈 DB 구성, 버전 변경 후 이력 유지, 잘못된 대상자 연결 거부, 동시 발송 요청을 검증한다.
