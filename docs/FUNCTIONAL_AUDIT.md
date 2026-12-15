# 배포 전 실제 기능 구현 감사

## 2026-12-15 · v1.0.0-rc.2-hotfix.9

[HF별 검증 기록](HF9_VALIDATION.md)과 [공개 전 검토](PUBLIC_REVIEW.md)를 함께 확인한다. 기준은 `feature/qrm-hf9-integration`의 `ced6df9`에서 변경한 미커밋 소스다.

- Windows x64 Portable ZIP은 74,974,847바이트이며 SHA-256은 `ab6d2b87999283ea2d570fcd3792217c49e025f90c7859f61dcf7d5505fbb434`다. SOURCE.sha256과 FILES.sha256의 4,441개 패키지 파일을 대조했다. 웹 파일은 새 production 빌드와, 백엔드는 저장소 원본과 일치한다. 별도 설정은 안전한 예시와 대조했다.
- 새 폴더에서 사전 점검 후 로컬 Mock API 18269와 전용 PostgreSQL 17.12 포트 55669를 사용했다. 비로그인 접근 거부, 최초 관리자 등록, Mock 수집, A·B 분리, 발송 비활성 및 이력 없음, 종료와 포트 반환을 확인했다. 재시작과 재로그인 후 보안 설정, 비활성 동기화 주기, A의 제목·본문·수신자·Excel 별명과 두 행, B의 검토 대기 상태가 유지됐다.
- 첫 실행 환경의 Windows 키 보호 제한을 해소한 뒤 별도 검증 스크립트의 수집 요청을 POST로 바로잡았다. 같은 ZIP을 새 디렉터리에 다시 풀어 전체 검사를 통과했다. 운영 데이터는 사용하지 않았다. 14건·33건 시나리오는 격리 SQLite API 시험에서 확인했다.

## 이전 감사 · RC.1

아래 판정과 수치는 이전 판에 한정한다.

2026-12-14 KST · v1.0.0-rc.1 작업 트리 · `feature/v0.2.0` · 기준 커밋 `4eb8a81`

**배포 보류.** 필수 22개 항목 중 배포를 Windows와 Linux로 나누어 23개 경로를 추적했다. 수정 후 A 16개, B 7개다. 사내 환경, 공개 권한, 최종 배포 파일은 승인되지 않았다. 이번 감사용 빌드는 기존 배포 파일을 교체하지 않는다.

## 판정 범위

[작업 지침](../AGENTS.md), [요구사항](REQUIREMENTS.md), [로드맵](ROADMAP.md), [인수인계](HANDOVER.md)를 대조했다. 이전 완료 보고와 통과 수는 증거에서 제외했다. 기존 RC의 파일 체크섬과 감사 시작 시점 소스 지문을 대조한 뒤, 이번 수정과 실험은 작업 트리와 별도 테스트 환경에서 수행했다.

- **A**는 명시한 실제 처리와 결과를 로컬에서 검증한 범위다. **B**는 실제 처리 코드가 있고 외부 운영 환경 대조가 남은 경로다. **C**는 부분 구현, **D**는 UI·Mock 전용, **E**는 미구현이다.
- 각 행은 해당 기능의 판정이다. 예를 들어 실제 DB 저장 판정은 QRadar 접속 판정과 분리했다. 운영 SMTP의 최종 배달과 Outlook 회신은 실측하지 않았다.
- 공통 경로는 화면 `frontend/src/pages/`, API `/api/v1`, 라우터 `backend/app/api/v1/`, 서비스 `backend/app/`, 테이블 정의 [models.py](../backend/app/models.py), 테스트 [backend/tests](../backend/tests)이다. 화면은 [main.tsx](../frontend/src/main.tsx)와 [ModulePage.tsx](../frontend/src/pages/ModulePage.tsx)에서 연결된다. 파일명 끝의 `.tsx`·`.py`와 테스트 함수의 `test_`는 표에서 일부 생략했다.
- **W**는 격리한 Windows Portable 및 PostgreSQL 17, **L**은 Docker Desktop의 Linux Compose·TLS·별도 볼륨, **M**은 Mailpit의 SMTP 및 수신 원문, **Q**는 외부 연결 없는 Real 어댑터 HTTP 계약 시험이다. 구체적인 확인값은 아래에 기록했다.

## 기능별 추적 결과

| 번호 | 판정 및 기능 | 화면 → 요청 | 실제 처리 → 저장·외부 동작 | 대조 근거 |
|---|---|---|---|---|
| 01 | B · QRadar REST | Integration.Console·Diagnostics → PUT /integration/settings, POST /integration/probe, /integration/register | integration.change·run_probe·register → qradar/live.LiveQRadarClient._request → HTTPS GET /api/help/versions, /api/siem/offenses 및 상세, 소스·룰 경로. 선택분만 log_source·qradar_rule에 등록 | Q, test_integration의 remote_failure, offense_shape_no_write_or_fallback, selective_registration. 인증 실패 시 Mock 대체 없음 |
| 02 | A · 수집·원본·중복 | Detections.ManualCollection → POST /collection/preview, /collection/runs, GET /collection/runs/{run_id}, /offenses/{key} | collection 라우터의 preview·start_run·process_run → 서비스 collection.store_response → collection_preview, collection_run, collection_run_item, offense.raw_json(JSONB) 및 검색 열 | W, test_manual_collection의 manual_mock_preview_confirmation_and_duplicate_preservation. 원본 ID, 출처, 대상 4명, 기존 제외 이력 및 중복 건수 확인 |
| 03 | A · 자동 매핑·재분류 | Catalog·Registry·Detections → /services, /policies, /log-sources/mapping, /offenses/mapping-test, /offenses/{key}/classification | catalog.save_policy, settings.bulk_mapping, classification.normalize·classify·by_description, detections.assign_policy → service, policy, log_source, rule_mapping, offense_decision | test_offense_mapping의 three_policies_and_conflicts, paged_search_raw_preservation_manual_and_history, Chrome zzmapping. 다른 시스템·다중 정책·미등록 소스 보류 |
| 04 | B · Ariel 실행·폴링·취소 | Integration.Diagnostics → POST /integration/ariel/preview, /integration/ariel/confirm. 수집은 /collection/runs | integration.preview_ariel·confirm_ariel → qradar/inspect, aql._execute, LiveQRadarClient.start_search·search_status·search_result·cancel_search·cleanup_search → /api/ariel/searches, /{id}, /{id}/results. 수집 이력 aql_execution | Q, test_integration의 ariel_offense_change_after_preview_blocks_search, test_manual_collection의 api27_ariel_collection_contract. 직접 생성한 검색만 정리 |
| 05 | B · 동적 Raw·Summary | Catalog.PolicyFields·QueryTest → PUT /policies/{key}, POST /collection/runs. 직접 /aql/test는 Mock 전용 | aql.render·bounded_query → collection.fetch_raw → summary.split_summary·validate_fields → extraction, log_row.payload, subject_case.config.summary_result. Real 집계는 Ariel 반환 열을 사용 | Q, W, test_dispatch의 dynamic_returned_rows, test_reviews의 multi_offense_mail. COUNT 외 DISTINCTCOUNT·SUM·MIN·MAX와 별칭, 대상자 누락, 복수 Offense별 행 확인 |
| 06 | A · 사용자·시스템·정책 분리 | Reviews → GET /reviews/{key}, POST /reviews/decide (merge) | collection.identify·validate_identity·persist, reviews.identity·members, templates.subject_data → subject_case.review_parent, log_row.subject_id 및 정책 스냅샷 | W, test_rc의 separate_systems, test_dispatch의 same_user_multiple_policies, new_subject_and_new_offenses_never_join_draft_or_history, test_reviews의 review_rejects_wrong_user. 명시적 선택만 연결 |
| 07 | B · 신규 탐지 자동 처리 | ManualCollection 또는 Operations → POST /collection/runs, PUT /ops/schedule | operations.run_window → collection.process_run → collect·extract·persist → collection_run_item.stages, offense, subject_case, log_row. 초기 검토 대기에서 정지 | W의 예약 실행으로 6단계 완료와 4명 분리 확인. Q의 신규 사용자 Raw·Summary·소명 DB 저장 확인. 실콘솔 연속 구간은 미검증 |
| 08 | A · 검토·제외 | Reviews → GET /reviews, POST /reviews/decide | reviews.checked·decide·record, progress.update_progress → subject_case.review, subject_progress_history | W, test_reviews의 group_and_exclude. 제외 사유 누락·다른 대상 병합 거부, 제외 이력 보존, 요청 건만 메일 작성 |
| 09 | A · 템플릿·변수 | Templates·Reviews → /templates/{kind}, /{key}/duplicate, /{key}/versions, POST /reviews/{key}/apply | templates.normalize_template·add_revision·resolve_template·render, materials.bindings·report → document_template, document_template_revision, subject_case.review.templates | W, test_templates의 templates_version_mapping_and_safe_subject_materials, test_dispatch의 missing_mail_variable_rejects_approval. 우선순위·버전·HTML 이스케이프 확인 |
| 10 | A · 사용자 정보·To/CC | Employees, Reviews.Composer → /employees, PUT /reviews/{key}/profile, /reviews/{key}/draft, GET /reviews/{key}/materials | employees.save_employee, roster.Directory, reviews.edit_profile·save_draft, mail.validate → employee, roster_import, subject_case.review | W·M, test_reviews의 review_people, composition_isolated_history_and_workbook. 대상자 이름·부서 치환, 최초 수신자 공란, 타인 주소 거부, 수신·참조 원문 대조 |
| 11 | A · XLSX | Reviews → GET /reviews/{key}/excel, /mail/{key}/archive/{dispatch} | reviews.excel, templates.excel_rows·safe_cell·workbook_bytes, mail.verified_attachment → openpyxl 파일 및 mail_dispatch.attachment | W·M, test_rc의 excel_safe_limits, test_reviews의 composition_isolated_history_and_workbook. 셀·행·시트, 식별자·수식 방어, 다운로드 바이트 확인 |
| 12 | B · 승인·SMTP | MailSettings·Reviews → PUT /mail/settings, /mail/sender, POST /mail/connect, /mail/test, /mail/{key}/approve, /mail/batch, /mail/{key}/send | mail.validate·approve·claim·send → smtp.deliver → SMTP 명령 및 MIME → mail_dispatch.snapshot·attachment·result | W·M, test_dispatch의 mailpit, change_and_reapprove. SMTP 수신 원문과 승인본 일치. 사내 인증·TLS·릴레이는 미검증 |
| 13 | A · 중복·실패·결과 불명확 | Reviews → /mail/{key}/send, /cancel, /resolve, /mail/stop | mail.claim 조건부 갱신과 전송 전 커밋, smtp.deliver의 RCPT·DATA 단계 판정, operations.recover → mail_dispatch.state, subject_case.review | W·M 동시 요청, test_dispatch의 delivery, transport, interrupted_send_recovers_without_resending, changed_attachment_and_partial_raw_blocked. 실패 주입 범위는 아래 구분 |
| 14 | A · 회신·완료·추가 소명 | Reviews, ModulePage.MailHistory → POST /reviews/{key}/transition, /reviews/export, GET /mail/history | reviews.transition·record·export_reviews, mail.history → subject_progress_history, subject_case.review, mail_dispatch, 선택 증빙 rc_control | W, test_dispatch의 lifecycle, original_bytes_evidence_and_new_round. 수동 회신일·내용, 검토 의견·완료 및 별도 차수 확인 |
| 15 | A · 예약 실행 | Operations → PUT /ops/schedule, GET /ops | operations.install·scheduler·perform·run_window → rc_control의 schedule, collection_run 및 항목. 다음 시점·중첩·진행 구간과 결과 저장 | W에서 실제 스레드 실행, test_rc의 scheduler_and_export. 수동 run 호출과 분리 |
| 16 | A · 실패 재처리·재시작 | Operations → POST /ops/run, GET /ops, /collection/runs/{run_id} | operations.recover·resume, collection.process_run·retry_summary, 서비스 extract → rc_control 체크포인트, offense.raw_json, collection_run_item.stages | W 중단 상태 재개, test_manual_collection의 resume_saved_raw_without_qradar_calls, summary_retry_uses_only_saved_raw. 이전 단계 재호출 금지 검증 |
| 17 | B · JDBC 연결·동기화 | HrIntegration → PUT /hr/settings, POST /hr/test, /hr/query-test, /hr/sync/preview, /hr/sync/{run_id}/confirm | hr.approved_driver·preview_sync·confirm_sync → hr_jdbc.run_jdbc → backend/jdbc/Worker.java → pgJDBC → hr_connection_settings, hr_sync_run, hr_staged_employee, employee | L 실제 JDBC와 권한 회수, test_hr_api 및 test_hr_jdbc. 사내 DB 종류·권한·컬럼은 미확정 |
| 18 | A · 인증·서버 권한 | frontend/src/Gate.tsx·Accounts → /access/session, /access/login, /access/users, 보호 API | access.login·hash_password·protect·authorized → rc_control의 account, 만료 세션 및 요청 출처 검사 | W·L, test_rc의 access. 무인증 401, 운영자 설정 변경·조회자 상세/첨부/승인 403, 무효 승인 지문 409 확인 |
| 19 | A · 감사 기록·조회 | Operations 감사 로그 → GET /ops | access.protect와 operations.status → rc_audit. reviews.record·catalog.update_policy와 템플릿 리비전에 업무별 변경 내역 보존 | W 원 DB와 복원 DB에서 일반 UPDATE 거부, Chrome에서 승인본 조회 경로 확인, test_rc의 access. 전 설정의 전후값은 제한 사항 참조 |
| 20 | A · 백업·복원 | Operations → POST /ops/backup, GET /ops. 복원은 관리자가 별도 DB에서 수행 | operations.backup → pg_dump -Fc, SHA-256 → pg_restore --single-transaction. 첨부도 DB 안에 저장 | W·L 실제 덤프, 복원 및 내용 해시 비교. 웹에서 DB 덮어쓰기 경로 없음 |
| 21 | A · 상태·자원 | ModulePage.ServiceStatus, Operations·Diagnostics → /collection/status, /ops, /diagnostics/status | collection.status, operations.status·metrics·free → 최근 collection_run, rc_control, HR 설정, Windows 시스템 API 또는 /proc, 디스크 사용량 | W·L 실행값, Chrome diagnostic. /health는 생존 확인용. SMTP 활성과 JDBC 등록 표시는 원격 연결 성공을 뜻하지 않음 |
| 22 | A · Windows 로컬 실행 | deploy/windows/tools/portable.py → 전용 Python·PostgreSQL·정적 GUI → 실제 로그인 및 업무 API | 새 경로에서 start -Mock -NoBrowser, stop -Mock 및 재시작. 로컬 DB·감사 로그·첨부 유지 | W, test_vdi의 local_spa_and_api_precedence. 기존 ZIP을 별도 추출하고 수정 소스·빌드를 적용한 시험본에 한정 |
| 23 | B · Linux 오프라인 구성 | deploy/linux/context.py·Dockerfile·compose.yaml → nginx HTTPS → deploy/docker/entry.py → API·PostgreSQL | 로컬 캐시로 네트워크 없는 빌드, pull 없는 Compose 기동, 전용 볼륨 및 컨테이너 재시작 | L, 수정본 정적 JS와 실행 이미지 확인. 새 배포 아카이브의 폐쇄망 반입·Rocky Linux 기동은 별도 검증 필요 |

## 수정 전 발견 사항과 조치

| 우선도 | 최초 판정 | 원인과 영향 | 적용한 수정과 회귀 확인 |
|---|---|---|---|
| High | C | 테스트용 Ariel과 수집용 폴링의 진행 상태가 달랐다. 사용자 조건만 있는 Raw 조회는 동일 사용자의 다른 Offense를 포함할 위험이 있었다. | [aql.py](../backend/app/aql.py), [live.py](../backend/app/qradar/live.py)에서 진행 상태를 공유하고 사용자 조회에도 INOFFENSE를 강제했다. 검색 완료 건수와 반환 행 불일치, 다른 Offense, 불완전한 페이지를 차단했다. Q 7개 경우로 재검증했다. |
| High | C | 식별용 DISTINCT 결과에 없는 룰·소스까지 요구했고, Raw 시간 매핑을 무시했다. 로그소스·설명으로 분류한 Real 탐지에서 룰이 아예 없으면 조회를 생략했다. | [classification.py](../backend/app/classification.py), [collection.py](../backend/app/collection.py)와 aql에서 검증된 조회 범위와 식별 열을 분리했다. 시간 별칭을 적용했다. Raw의 소스는 필수다. 생략된 룰은 단일 후보만 허용하고 룰 자체가 없는 설명 매핑은 빈 룰로 구분한다. 임의의 룰 ID를 만들지 않는다. |
| High | C | 분류만 끝나고 Raw 조회가 보류된 건이 성공으로 집계됐다. Real 시뮬레이션이 로컬 집계로 실제 결과를 대신할 수 있었다. | [수집 라우터](../backend/app/api/v1/collection.py)에서 보류를 부분 실패로 유지하고 [운영 서비스](../backend/app/api/v1/operations.py)에서 정상 구간 진전을 제한했다. Real 시뮬레이션은 조건이 맞는 보존 Summary만 사용한다. 미일치 시 409로 중단한다. Mock 동기화·시나리오·직접 실행에 모드 검사를 보완했다. |
| High | C | 정식 수집 직후 검토 기록이 비어 있으면 기존 진행 상태 API가 업무 순서를 우회할 수 있었다. 예전 회귀 시험도 이 변경을 성공으로 기대했다. | [progress.py](../backend/app/api/v1/progress.py)에서 정식 수집·Real·검토 건의 직접 변경을 거부한다. 기존 시험에서 409와 정식 제외 후 이력 보존을 함께 검사한다. 기존 편집 화면은 해당 건을 통합 목록으로 안내한다. 연결된 하위 건을 통계에서 제외했고 상세 조회의 원본 범위 검사도 보완했다. |
| High | C | Linux API 이미지에 pg_dump가 없어 DB 백업 버튼이 컨테이너에서 실패할 수 있었다. | [Dockerfile](../deploy/linux/Dockerfile)에서 기존 PostgreSQL 이미지의 도구와 필요한 라이브러리를 가져온다. 백업 프로세스에만 라이브러리 경로를 적용했다. L에서 GUI와 같은 API로 백업 후 별도 DB에 복원했다. |
| Medium | C | 감사 로그에서 인증 사용자의 상세 조회·첨부 다운로드·조회 권한 거부가 빠졌다. JDBC 등록 표시는 재시작 직후 메모리만 참조했다. | [access.py](../backend/app/access.py)에 민감 조회와 권한 거부를 기록하고 DB에 저장된 JDBC 설정으로 등록 여부를 판정한다. 조회 요청의 본문·주소·쿼리 문자열은 감사 데이터에 복사하지 않는다. W·L에서 재시작 후 대조했다. |
| Medium | 시험 부족 | Mailpit 시험은 수락 문자열에 의존했고 기존 다운로드 시험은 파일명만 검사했다. 통합 화면에서 승인본 버튼의 자동 클릭이 한때 시간 초과됐다. | [SMTP 시험](../backend/tests/test_dispatch.py)에서 Message-ID로 원문을 찾아 승인 HTML·첨부·셀까지 확인한다. [Chrome 시험](../frontend/tests/reviews.spec.ts)에서 보관본 HTML과 다운로드 바이트를 대조한다. 기존 대화상자 스타일을 통합 화면에 연결하고 Chrome과 W에서 재확인했다. [CI](../.github/workflows/ci.yml)에 시험용 Mailpit HTTP 포트를 추가했다. |

### UI·Mock·미구현 구분

- 최종 필수 경로에서 UI만 있고 호출이 없는 버튼이나 고정 성공 응답으로 대체된 경로는 확인되지 않았다. 재분류는 분류 의도만 저장하며 후속 재처리 결과로 소명 생성을 판단한다. 수집 접수의 HTTP 202는 완료 증거에서 제외했다.
- **D에 해당하는 의도적 시연 경로**는 `/mock/*`, `/offenses/collect`, `/offenses/scenario`, `/offenses/{key}/run`, `/sync/{kind}`, 정책 편집기의 `/aql/preview`와 `/aql/test`다. Real의 대체 경로는 01·02·04·05·16번이다. 보존 자료 시뮬레이션은 신규 원격 조회가 아니다. Real 편집기의 임의 SQL 실행이나 무제한 AQL은 제공하지 않는다.
- TODO, FIXME, Stub, 빈 분기, 고정 통계, 화면 메모리 의존을 실행 경로와 함께 조사했다. QRadar 기본 클래스의 NotImplementedError는 어댑터 인터페이스에 남는다. Live 클라이언트의 설정 누락은 연결 오류를 반환하게 변경했다. 예외 클래스·기반 클래스의 빈 본문, 지표 획득 실패 시 표시와 시연용 고정 자료는 실제 업무 결과로 산정하지 않았다.
- **필수 23개 이외의 부분 구현(C)** 은 보존 기간별 대상 미리보기, 일정·회신 기한으로 한정된 설정 이관, 화면 세션에 한정된 정책 작성·검증 표시, 전체 설정의 변경 전후값 일괄 대조다. 검증 동작 자체는 서버의 policies/validate에서 저장 전 검사 후 롤백한다. 활성 정책과 버전은 DB에 저장된다.
- **미구현(E)** 은 관리자 승인에 의한 보존 만료 데이터 삭제 실행, 연동 비밀의 암호화 영속 보관, 외부 불변 감사 저장소다. 보존 설정을 실제 삭제로 간주하지 않는다. 자동 삭제는 꺼져 있으며 이번 감사에서 삭제를 수행하지 않았다. 자격증명은 영속 저장하지 않는다. QRadar·SMTP 실행 설정을 다시 입력하고 JDBC 비밀번호를 다시 공급해야 한다. 자동 재연결·무인 복구를 보장하지 않는다.

## 검증 기록

### W · DB, 실제 스케줄러와 재시작

1. 기존 Portable ZIP을 별도 디렉터리에 풀고 수정한 애플리케이션을 적용했다. 기존의 DB·백업·서비스와 다른 포트를 사용했다. 최초 설정 키로 관리자와 합성 운영자·조회자를 생성했다. 예상하지 않은 계정에 대한 설정 변경·첨부·승인 접근을 서버가 차단했다.
2. 정책별 동적 집계와 메일·Excel 템플릿을 등록하고 일정만 활성화했다. `/ops/run`을 호출하지 않았다. 스레드가 실행한 작업은 성공 1, 제외 2, 미분류 6, 실패 0이었다. Offense 7001의 6단계가 모두 완료됐고 Raw 5행을 4명으로 분리했다. 승인·메일 발송은 발생하지 않았다. CPU·메모리·디스크 값은 운영체제에서 읽었다.
3. B 대상은 사유를 남겨 제외하고 A 대상의 이름·부서·직급을 수정했다. 대상별 Summary의 n은 2였다. 수신자와 참조자를 수동 입력하고 잘못된 승인 지문을 거부한 후 올바른 지문으로 승인했다. 동시 발송 두 요청의 결과는 200과 409였다. 수동 회신과 검토 완료 후 재시작했다.
4. 복구 시험에서는 감사용 DB에 실제 작업의 범위를 복사해 running 작업·pending 항목을 구성했다. 재시작한 서버가 이를 완료하고 중복 1건으로 처리했다. 소명 4건·발송 1건이 그대로 유지됐다. 프로세스를 강제 종료하거나 실제 전송 중에 전원을 차단한 실험은 아니다.
5. 별도 Chrome에서 로그인 후 완료 탭의 승인본, Raw 분리, 다운로드, 기존 편집 차단, 복구 이력과 감사 로그까지 대조했다. 초기 자동 클릭이 시간 초과됐을 때 브라우저 요청·다운로드 이벤트를 추적했다. 최종 빌드에서는 명시적 스크롤이 없는 추가 시험도 통과했다.
6. `/ops/backup`의 덤프 SHA-256 확인 후 독립 DB에 복원했다. 두 DB에서 업무 테이블 9개의 정렬된 행 내용 해시 및 수량이 일치했다. offense 9, subject_case 4, log_row 5, subject_progress_history 4, mail_dispatch 1, document_template 2, document_template_revision 2, collection_run_item 9, aql_execution 2였다. 원본 JSONB·사용자 키·단계·Summary·회신 상태 및 보관본을 별도 검사했다. 양쪽에서 rc_audit 변경을 시도해 DB 트리거의 거부를 확인했다. 테이블 비교는 백업 시점 기준이며 이후 중단 작업 시험용 행은 비교에서 제외했다.

### M · 실제 SMTP 수신

- 로컬 Mailpit을 별도로 기동하고 SMTP로 전송했다. 격리 수신함의 메시지는 1통이었다. Mailpit HTTP API로 받은 MIME 원문에서 To·Cc·제목을 대조하고 HTML과 첨부를 디코딩했다. 승인본, 수신본, DB 보관본 및 Chrome 다운로드를 비교했다.
- HTML SHA-256은 `4233940f2aa62f3c5c26137281e91285f0fee11cca5ab5e5b9da384e98ed90dd`다. XLSX는 4,987바이트이며 SHA-256은 `b724483ab84c8f3681c4403d54011a367edf41f7007e5dea3070e516f83aaa4b`다. 이 값은 해당 합성 시험의 산출물에만 적용된다.
- openpyxl로 연 단일 시트 detail의 첫 열은 marker, A-01, A-02 순서였다. B-01은 HTML과 셀에 없었다. 부분 수락, 타임아웃, 결과 불명확 및 잠금 상태는 테스트 대역과 저장 상태를 이용한 실패 주입으로 검증했다. Mailpit의 정상 수신 실험과 구분한다.

### Q · Real 어댑터 계약

- [API 27.0 회귀 시험](../backend/tests/test_manual_collection.py)은 httpx.MockTransport로 실제 LiveQRadarClient의 전송 경계만 대체한다. SEC·Version·Range, GET 상세, 생성할 쿼리의 Offense·소스·사용자 조건, WAIT → EXECUTE → SORTING → COMPLETED, 취소 요청과 임시 검색 삭제를 검사한다.
- 7개 경우는 정상, Description 단독 매핑, 다른 Offense, 불완전한 Content-Range, record_count 불일치, 시간 초과, 모호한 룰이다. 원본 보존, 정상 행의 귀속 및 반환된 MAX 별칭, 실패 시 Raw·대상자 미생성을 DB로 확인했다. 별도 테스트에서 인증 실패·설정 변경·검색 정리 실패 및 재처리를 다뤘다.
- 연결 대상은 합성 전송 계층과 로컬 모의 서버로 제한했다. 7.5.0 UP14 장비에서 캡처한 실응답으로 검증한 결과는 없다.

### L · 실제 JDBC, Linux 백업 및 Migration

- 기존 캐시 이미지로 API를 빌드하고 Compose로 독립 PostgreSQL, API, TLS 프록시를 기동했다. 신규 연결 시험을 위해 테스트 DB 전용 인증서를 생성하고 별도 원본 DB와 SELECT 권한만 부여한 합성 계정을 사용했다. 앱은 빈 DB의 검증 프로필로 시작했다.
- 실제 Java Worker와 pgJDBC 42.7.15를 통해 PostgreSQL로 접속했다. sslmode=verify-full, 허용 호스트 및 드라이버 해시 검증을 유지했다. 연결 진단, SELECT 결과 2행, 임시 테이블 2행과 확정 전 명단 0행, 확정 후 사번 0012·0034 및 이름·부서·이메일을 SQL로 대조했다. 원본의 SELECT 권한을 회수하자 동기화가 502로 실패했고 기존 명단은 보존됐다.
- 컨테이너 재시작과 수정 이미지 재기동 후 2행·연결 설정 유지, 메모리 비밀번호 소실 및 임시 테이블 정리를 확인했다. Linux의 백업 API로 생성한 덤프 체크섬을 검증하고 별도 DB로 복원했다. employee 2행, hr_sync_run 2행, hr_connection_settings 1행의 수와 내용 해시가 일치했다.
- 추가 DB에서 Alembic `e901ace91a01`에 합성 시스템을 등록하고 백업 후 `f101ace11a01`로 올렸다. 기존 값 유지와 Alembic check 통과를 확인했다. 업데이트 전 덤프를 별도 DB에 복원해 이전 리비전과 합성 시스템 값도 대조했다. Windows에서도 Alembic check가 통과했다.

### 재검토와 자동화

| 차수 | 결과 |
|---|---|
| 1차 | 코드·DB·버튼을 추적해 수집, 승인 우회, Linux 백업 결함을 수정했다. 수집·연동·상태 관련 48개 통과 후 W·M·L에서 실제 출력 확인 |
| 2차 | 감사 범위 확대 후 전체 회귀 시험에서 147개 통과, 1개 실패. DB가 없는 비로그인 조회가 401 대신 500을 반환했다. 인증 전 조회의 감사 DB 의존성을 없앴다. Description 단독 매핑 사례를 추가하고 관련 26개 재검증 |
| 3차 | 최종 Backend Pytest **149개 통과, 실패 0, 건너뜀 0**. JDK 및 Mailpit 활성화. TypeScript `tsc --noEmit`과 Vite Production Build 통과. 최종 Chrome 기본 8개와 업무 흐름 13개 통과. 다운로드와 실제 로그인은 W에서 추가 확인 |

브라우저의 메뉴·레이아웃·성공 문구 검사는 화면 확인에 한정했다. 일반 테스트의 인증 우회 fixture, SQLite, 가짜 JDBC 드라이버, SMTP 대역으로 확인할 수 없는 부분은 W·M·L에서 별도로 검증했다. 회귀 시험 재실행 시 `QRM_JAVA_HOME`은 javac가 있는 JDK를 지정한다. `QRM_TEST_MAILPIT=1`에는 로컬 SMTP 11025와 HTTP 18025가 필요하다. HTTP 포트는 `QRM_TEST_MAILPIT_HTTP_PORT`로 변경할 수 있다. [CI 설정](../.github/workflows/ci.yml)의 원격 실행은 수행하지 않았다.

## 사내 검증 및 배포 차단 요소

1. **QRadar** — 01·04·05·07의 실제 API 버전, TLS·인증, 페이지 경계와 완료 건수, 룰 구조, 장비 시간과 event_time 필드, 사용자별 동적 집계 및 취소·삭제 권한을 대조한다. 등록된 정책에서 새로운 합성 대상자를 검출하고 누락 구간 복구를 확인한다. 인스턴스마다 DB를 분리한다. 같은 Offense ID에 뒤늦게 추가된 이벤트는 자동 반영하지 않는다.
2. **메일·인사** — 12·17의 사내 SMTP 인증·TLS·허용 도메인·릴레이 수락 기록, JDBC 드라이버·실제 읽기 전용 권한·조회 열·인코딩을 승인된 환경에서 확인한다. 결과 불명확 시 관리자 확인 전 재발송하지 않는다. JDBC 검증은 PostgreSQL에 한정했다.
3. **운영·배포** — 23의 대상 Linux와 사내 Windows 정책, 신규 패키지의 오프라인 설치·재기동·복원, 포함 바이너리 권리와 보안 검토가 남았다. 단일 서버·단일 프로세스 기준이며 장기 장애와 여러 프로세스 동시 실행은 검증하지 않았다. 운영자 간 담당 범위 분리, 계정 회수, 인증정보 관리, 보존·감사 정책의 잔여 사항도 승인 전에 판단해야 한다.
4. **산출물 경계** — 기존 STEP 및 RC 아카이브는 감사 수정 전 파일이다. 이번 작업은 감사용 빌드와 검증까지만 수행했다. 다음 배포 요청에서 수정본으로 패키지를 다시 만들고 체크섬·민감정보·실행 절차를 확인해야 한다. 기존 업무 DB, 패키지, 미커밋 작업을 유지했으며 커밋·Push·Tag·Release는 수행하지 않았다.
