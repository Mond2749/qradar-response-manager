# STEP 6 통합 개발 인수인계

## STEP 6-0~6-5 · 2026-12-14

- 사용자 확인으로 기존 qradar-response-manager 저장소에서 진행했다. feature/v0.2.0, 시작 HEAD ac11a00, 미커밋 파일 13개에 Ariel 승인, 진단, 화면, 테스트와 문서 작업이 있었다. 새 저장소와 Clone은 사용하지 않았다.
- 기존 STEP 4 수동 수집·중복 방지·Trace ID, STEP 4-1 KST 검색, STEP 5 템플릿·대상자별 Excel 및 메일 미리보기를 재사용했다. 신규 메일·소명 기능 없이 로그소스 일괄 지정, 시스템별 Description 정책과 수동 분류, 원본 JSONB와 조회, Mock Raw/Summary 시험을 추가했다.
- 변경 전 Pytest 91개 통과, JDK 10개 건너뜀. TypeScript와 Production Build 통과. 인수 당시 브라우저 검증에서 제외했던 업무 흐름도 이번에 격리 실행했다.
- PostgreSQL 17 격리 DB에서 이전 head c0428a71b365를 거쳐 d630fb5182aa로 올렸다. 기존 HR SQL 모델의 타입을 마이그레이션의 TEXT와 일치시켰다. Compose는 로컬 이미지에 현재 소스를 읽기 전용으로 마운트했다. 원본 jsonb 타입과 재수집 중복, 재시작 뒤 데이터 유지를 확인했다.
- Mock 진단 미리보기와 승인 사이의 시각 변동을 고쳤다. 사내 QRadar·인사 DB·SMTP 연결은 수행하지 않았다. 신규 업무 전 운영 양식, 집계 기준, 역할과 접근·보존 정책을 결정해야 한다. 현재 관리자 확인은 로컬 담당자의 명시적 조작이며 인증·역할 검증은 미구현이다.
- 현재 검증 결과는 Pytest 99개 통과·JDK 필요 10개 건너뜀, TypeScript 및 Production Build 통과, Chrome 기본 7개·업무 13개·PostgreSQL 2개 통과다. 운영 DB, 실제 SMTP·QRadar·인사 DB와 사내 VDI는 미검증이다.
- Windows 검증 ZIP의 내부 파일 해시 4,419개와 외부 SHA-256을 대조했다. 사전 점검, Mock 기동·재시작, Offense 원본과 대상자 4명, AQL 및 소명 이력 유지, 빈 프로필 격리, 종료를 확인했다. 암호화 실패가 빈 키 파일을 남기지 않게 했다. ZIP은 작업 트리의 기존 미커밋 Ariel 승인 흐름까지 포함하므로 커밋 단독과 구분한다.
- 검증판은 [오프라인 안내](../deploy/README_OFFLINE.md)에 따라 별도 디렉터리와 포트에서 시험한다. 기존 0.1.0 패키지와 태그는 유지한다.

## 인수 전 상태

작업 브랜치는 `feature/v0.2.0`이며 시작 기준 `fd650da16ccb3f37e049e1c09ac7e3ca0b4c9fa9`와 `v0.1.0-final` 태그를 보존했다. STEP 4, STEP 4-1, STEP 5는 구현·검증됐으며 STEP 5 변경은 `f778955`에서 커밋했다. STEP 6 QRadar 진단은 일부 진행 중이다.

- STEP 6 체크포인트: `92731b5`는 QRadar 사전 점검을 저장된 Console 주소로 제한하고, `9d5119a`는 지원 API Version 선택을 추가했으며, `d4acd8a`는 검토 확인형 진단 JSON 내보내기와 Trace ID를 추가했다.
- 검증: HR staging 변경 후 Backend 전체 Pytest **89 passed, 10 skipped**(검증 환경에 JDK가 없어 Worker 실행이 필요한 항목은 skip; HR API 6개 통과). HR 설정 영속화 변경 시점에는 **88 passed, 10 skipped**였으며, staging API는 합성 JDBC 응답으로 별도 검증했다. 앞선 임시 Temurin JDK 검증에서 합성 JDBC Worker 16개를 포함해 Backend **97 passed**를 확인했다. QRadar 통합 테스트 **26 passed**. Alembic 단일 HEAD와 오프라인 SQL 생성, Python compileall 통과. 브라우저 **6 passed**, TypeScript 검사와 Production Build 통과. STEP 6 전체 개발의 최종 검증은 아직 아니다.
- JDBC: 별도 JVM Worker, SHA-256 기반 승인 Driver registry, DB에 저장되는 비밀정보 제외 연결 설정, 필드 매핑, 검토용 staging·원자 반영·이력을 구현했다. 비밀번호는 백엔드 메모리에서만 유지하며 재시작 시 사라진다. SQL 조회 미리보기는 결과 컬럼과 건수만 반환한다. 일반 PATH에 Java를 설치하지 않았고 실제 JDBC Driver나 회사 인사 DB에는 연결하지 않았다.
- 외부 연결: 실제 QRadar, 인사 DB, SMTP Relay, Mailpit에는 연결하지 않았고 실제 메일도 발송하지 않았다. 운영 PostgreSQL과 기존 오프라인 패키지도 변경하지 않았다.
- 인수 당시 후속 후보로 QRadar API/AQL 호환성 진단 보완, staging 자동 만료·보관 정책, 비활성 HR 후보 처리 기준, Driver별 TrustStore 검증, 사용자 인증·관리자 권한, 메일 편집기·수신자 설정, SMTP 승인·발송 이력·중복 방지, 전체 회귀 검증 및 beta 패키징.
- Git: 기존 태그와 이력은 유지했다. Push하지 않았다. 미추적 `backend/.pytest-final-step5/`는 사용자 데이터로 보존 중이다.

## 수집 방법과 로그 위치

**탐지 현황 → QRadar 수동 수집**에서 기간과 선택적 Offense ID를 입력해 미리보기한다. 대상 분류와 범위를 검토하고 별도 승인해야 수집이 시작된다. 작업 상태와 결과별 Trace ID는 화면에서 확인한다. 자동 수집은 없고, 실패 시 Real에서 Mock으로 대체하지 않는다.

**소명자료 템플릿**에서 메일·요약·Excel 템플릿을 공통/시스템/정책 범위로 관리하고 버전 이력을 확인한다. 소명 건 편집 화면의 미리보기는 유효한 현재 수신자 매핑과 대상자 전용 로그를 재검증한다. 메일 HTML 미리보기 및 XLSX 다운로드는 생성하지만 실제 메일은 전송하지 않는다. 제목에는 `{{case_id}}`를 사용할 수 있다.

소명 날짜 검색은 KST 기준이다. 탐지일, 실제 요청일, 완료일 및 상태 변경일은 서로 다른 의미로 조회한다. `requested_at`은 nullable이며 실제 발송 요청을 구현하기 전까지 채우지 않는다. 과거 완료/상태 이력이 없는 경우 날짜를 추정하지 않는다.

메일 경계: 운영은 내부망·폐쇄망이며 인터넷 직접 연결을 허용하지 않는다. Graph/Outlook API, Microsoft 365 OAuth 및 메일함 접근은 제외한다. 후속 메일 단계에서 기존 SMTP Relay 설정(Host, Port, 인증 방식, TLS, From, CC, BCC, Reply-To), 승인·발송 이력을 구현할 계획이다. 개발 검증은 Mock/Mailpit으로 한정하고, 사용자는 Outlook에서 회신을 수동 확인한다.

실행 데이터 경로의 `logs\collection.log`, `logs\aql.log`, `logs\error.log`를 같은 Trace ID로 확인한다. 기본 Windows Portable 경로는 실행 폴더의 `data\logs`; `portable.json`의 `data_root`를 변경했으면 해당 폴더 아래 `logs`다. 자세한 진단 ZIP 생성 및 반출 주의는 [장애 대응 안내](TROUBLESHOOTING.md)를 따른다.

## 인수 전 다음 작업 및 미검증 사항 · 현재 순서는 로드맵 우선

1. QRadar API 응답 구조 및 제품/API Version 호환성 진단을 보완한다. AQL 검색은 실행 전 정확한 쿼리·대상·기간·건수 미리보기와 명시적 확인이 필요하다. 승인된 현장 시험 전까지 실제 콘솔 호환성은 미검증이다.
2. staging 자동 만료·보관 정책과 HR 퇴사·비활성 후보 처리 기준을 확정한다. 실제 회사 인사 DB를 사용하지 않는다.
3. Driver별 TrustStore 검증과 사용자 인증·관리자 권한을 구현한다. 운영 권한이 확정되기 전까지 기본 연결 비활성화와 내부 호스트 허용 목록을 유지한다.
4. 템플릿 편집기 및 동적 수신자, Mock/Mailpit SMTP, 승인·중복 방지·발송 이력을 순서대로 구현한다. 실제 발송은 별도 승인 전까지 비활성화한다.
5. 전체 회귀 검증, 문서·오프라인 beta 패키지를 최신 소스 기준으로 갱신한다. 기존 v0.1.0 산출물과 태그는 보존하고 GitHub Push는 별도 승인 전까지 하지 않는다.

운영 QRadar 호환성, 실제 PostgreSQL 운영 DB 마이그레이션, Windows VDI 정책과 실제 장애 환경은 확인하지 않았다.

---

## STEP 3-1 당시 인수인계 기록 (2026-12-13)

아래 내용은 STEP 4 개발 전의 환경·오프라인 패키지 검증 스냅샷이다. 현재 실행 상태나 STEP 4 포함 패키지로 해석하지 않는다.

## VDI 폐쇄망 반입판

[오프라인 안내](../deploy/README_OFFLINE.md)에 따라 Windows x64 Portable을 먼저 사용한다. 각 ZIP 루트에도 안내서와 공식 API 참조표를 동봉한다. 기본 접속 포트는 8000이다. 빈 시험 DB와 시연 DB는 분리한다. 가상 자료 확인에는 start.bat -Mock을 사용하고 stop.bat -Mock으로 종료한다. 종료 후 빈 DB에서 start.bat을 실행한다. 아래 개발 PC의 DB 볼륨과 기존 16건은 전달하지 않는다. 승인된 영구 저장소와 현재 Windows 프로필 보존 여부를 우선 확인한다.

### 당시 개발 환경 스냅샷

| 확인 항목 | 결과 |
| --- | --- |
| Docker Compose | 구성 검증 통과. frontend, backend, postgres 실행 중. backend와 postgres의 상태 검사는 healthy |
| 로컬 접속 | [웹 콘솔](http://127.0.0.1:5173) · [API 연동 설정](http://127.0.0.1:5173/integrations) · [API 문서](http://127.0.0.1:8000/docs) |
| 로컬 API | 프런트엔드 경유 `GET /api/v1/health` 응답 정상. 이 응답은 QRadar 접속 여부를 나타내지 않는다. |
| 실행 중인 연동 설정 | `GET /api/v1/integration/settings`에서 Mock, SSL 검증 켜짐, 자동 수집 꺼짐, SEC 토큰 및 사용자 CA 미등록 확인 |
| 현재 제한 | 연결 5초, 검색 20초, 최대 10건, 최대 60분. 자동 수집 주기 30분은 설정값만 보관하며 예약 작업은 없다. |
| 데이터 | 기존 PostgreSQL 볼륨 `pgdata` 유지. 호스트 포트는 55432. 최신 적용 마이그레이션은 `9f72d43c315a` |

### 당시 구현 및 검증 범위

- [STEP 3](STEP3.md)의 시스템·로그소스·정책·룰 매핑, 예외 판정, Mock 수집, 대상자별 로그 분리와 가상 명단 매핑을 유지한다. 가상 별빛포털의 로그소스 9601, 룰 9651, Offense 960001과 대상자 A의 로그 2건은 재검증용으로 남아 있다.
- [연동 시험 화면](http://127.0.0.1:5173/integrations)의 Real 모드는 수동 진단에만 적용된다. 인증·버전, Offense, 로그소스, 룰, Ariel 검색을 각각 시험한다. Offense와 검색 응답은 마스킹된 구조와 필드 매핑 결과로 확인한다. 진단만으로 업무 DB에 Offense, 소명 건, 원본 로그 또는 검색 이력이 생기지 않는다.
- **선택 등록**은 로컬 DB에 신규 룰·로그소스 ID와 이름을 저장한다. 기존 매핑과 이름은 유지한다. 정책·예외를 편집해도 로컬 데이터가 바뀐다. 현재 시연 DB는 그대로 두고 운영 명칭의 저장이나 매핑 시험이 필요하면 별도로 승인된 시험 DB를 사용한다.
- STEP 3-1 당시 검증에서 **Pytest 68개, 기본 브라우저 4개, 업무 흐름 브라우저 8개**가 통과했다. 이는 STEP 4 변경 전 결과다.

## 추가 구현 · 담당자 소명 진행 관리

[대시보드](http://127.0.0.1:5173/)에서 전체 기간의 상태별 건수와 미완료, 완료율을 조회한다. 마이그레이션 전후 기존 16개 테이블의 원래 컬럼 값이 일치했고, 기존 대상자 건 16건은 모두 소명 대기로 시작했다. 별도의 PostgreSQL 스키마에서 일괄 변경, 이력, 재수집, 완료율을 검증하고 시험 트랜잭션을 롤백했다.

1. [소명 처리](http://127.0.0.1:5173/responses)에서 Offense·사용자·정책을 확인한다. 같은 사용자라도 정책마다 별도 소명 건이다. 대상자나 상태를 눌러 진행 상태를 선택하고 소명 내용·검토 의견과 변경 사유를 저장한다.
2. 여러 건은 체크박스를 선택하고 **일괄 상태 변경**에서 대상과 사유를 확인한다. 각 건의 소명 내용과 의견은 유지된다. 다른 화면에서 갱신한 건이 있으면 전체 저장을 보류하므로 새로고침 후 확인한다.
3. 소명 제외 사유는 필수다. 제외 건도 전체에는 포함되며 완료율 분모와 미완료에서는 빠진다. 완료하면 서버가 완료일을 기록한다. **재오픈 → 소명 저장**으로 소명 진행 중으로 전환하고 과거 완료 시각은 [소명 이력](http://127.0.0.1:5173/history)에 남긴다.
4. 재수집 시 진행 상태와 의견은 유지된다. 소명 변경은 탐지 결과, 수신자 매핑이나 메일 발송 상태에 영향을 주지 않는다. 인증 연계 전에는 모든 변경 담당자가 **로컬 담당자**로 표시된다. [API와 집계 기준](STEP3.md#progress)을 참고한다.

## 내일 수동 시험 순서

저장소 루트에서 PowerShell로 상태를 먼저 확인한다. 서버가 이미 실행 중이면 그대로 사용한다. 상세 명령과 오류별 대응은 [QRadar 연동 시험 안내](QRADAR_INTEGRATION.md), 로컬 실행 방법은 [README](../README.md)를 참고한다.

```powershell
docker compose config --quiet
docker compose ps
# 서비스가 중지된 경우에만 실행
# docker compose up -d --wait
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health
Invoke-RestMethod http://127.0.0.1:5173/api/v1/integration/settings |
    Select-Object mode, verify_ssl, auto_collect, has_token, has_ca
```

1. 승인된 콘솔 주소와 포트, 신뢰할 CA, 최소 권한의 시험용 토큰, 조회가 허용된 Offense를 준비한다. 로컬 웹에 사용자 인증이 없으므로 전용 단말의 루프백으로만 접근한다. Windows와 백엔드 컨테이너에서 DNS, TCP, TLS를 차례로 확인한다.
2. **API 연동 설정**에서 Mock 상태와 가상 Offense 7001을 확인한다. Real을 선택하고 HTTPS 콘솔 원점과 필요한 CA를 설정한다. SSL 검증을 유지하고 자동 수집은 꺼 둔다. 토큰은 비밀 관리 환경에서 주입하거나 로컬 화면에 임시 입력한다. 실제 값을 저장소나 명령행에 기록하지 않는다.
3. API Version을 비워 둔 채 설정을 적용하고 **인증 · 버전**을 실행한다. 현장 지원 버전을 확인해 다시 적용한다. 버전 조회 후 각 API의 접근 권한을 개별 확인한다.
4. 최근 Offense **1~5건** 및 허용된 ID 한 건을 조회한다. Rule ID, Log Source ID, 유형, 발생·갱신 시각과 정규화 결과를 대조한다. 마스킹된 `offense_source`의 의미는 승인된 콘솔에서 확인한다. 응답 본문과 개인 식별값은 복사하지 않는다.
5. 로그소스와 룰을 조회해 기존 ID 충돌, 변경, 미매핑을 구분한다. 기본 Notification·Offense 식별 기준과 혼합 룰 처리 근거를 확인한다. 시연 룰 번호를 운영 예외로 사용하지 않는다.
6. 허용된 시험 DB에서 활성 정책과 룰·소스 매핑이 확인되면 짧은 기간과 적은 건수로 Offense ID 방식, User ID 방식 순서로 Ariel을 시험한다. 두 방식 모두 기준 Offense ID가 필요하다. 필드명과 시간대, 사용자 혼입 차단, 검색 취소·정리 결과를 확인한다. 정리 여부가 불명확하면 재시도 전에 잔여 검색을 확인한다.
7. 시험 후 토큰과 임시 CA를 지우고 URL·버전을 비운 뒤 Mock으로 복귀한다. 외부에서 주입한 설정도 원복하고 위 조회 명령으로 재확인한다. 시험용 토큰 폐기를 확인한다.

화면에서 적용한 연결 설정은 백엔드 프로세스 메모리에만 남는다. 재시작 시 `QRADAR_MODE`, `QRADAR_CONSOLE_URL`, `QRADAR_VERSION`, `QRADAR_SEC_TOKEN`, `QRADAR_CA_FILE`과 기본 제한을 다시 읽는다. 파일 방식 CA는 컨테이너에서 읽을 수 있도록 읽기 전용으로 연결한다. 기본값과 주입 방법은 [환경변수 예시](../.env.example)와 연동 시험 안내를 참고한다.

## Git 및 자료 관리

이번 추가 작업은 `main` 브랜치의 기존 커밋 `cb11144`에서 시작했다. 기존 이력과 개발 DB는 보존했다. GitHub Push는 수행하지 않았다. 기존 `v0.1.0` 태그는 `cb11144`를 가리키므로 덮어쓰지 않는다. 브라우저 시연 시험은 격리 DB에서 진행했고 Compose 대상 검증은 `VERIFY_ONLY=1`로 기존 가상 자료를 조회했다.

**실제 운영 데이터와 API 응답은 저장소 외부에서 관리한다.** [.gitignore](../.gitignore)는 환경변수 파일, 인증서·개인키, HAR 캡처, JSONL 파일과 모든 깊이의 `private/`, `secrets/`, `certificates/`, `operational_data/`, `api_responses/`, `exports/`를 제외한다. `.env.example`은 Git에 포함되므로 실제 값을 넣지 않는다. Mock과 프로젝트 설정에 필요한 일반 JSON은 유지한다. 일반 JSON과 SQL 덤프는 확장자만으로 제외되지 않으므로 커밋 전 내용을 확인한다.

### 당시 다음 개발 계획 (이후 STEP 4에서 구현)

**당시에는 STEP 3-2에서 실제 Offense 수집 파이프라인을 연결할 계획이었다.** 해당 파이프라인은 현재 STEP 4에서 구현했으나 운영 환경 확인은 남아 있다.

이 기록 작성 당시 STEP 5는 미착수였다. 현재는 템플릿·미리보기·대상자별 XLSX를 구현했으며 후속 단계의 검토 승인과 SMTP Relay 발송은 여전히 미완료다.

## 폐쇄망 장애 진단

진단판에서 `diagnose.bat`으로 먼저 점검하고, 기동 실패 시 `data/logs/startup.log`와 `error.log`를 확인한다. 수동 수집 실패는 Trace ID와 `collection.log`, `aql.log`, `error.log`를 대조한다. 시연 프로필에는 `-Mock`을 붙인다. 서버가 꺼져 있어도 `collect_logs.bat`으로 마스킹된 ZIP을 만들 수 있다. [장애 대응 안내](TROUBLESHOOTING.md)를 참고한다. 실제 QRadar 연결 검증은 승인된 현장 시험으로 남아 있다.

### STEP 3-1 당시 오프라인 패키지 검증 (STEP 4 이전)

- Windows Portable은 별도 폴더와 포트에서 `preflight.bat`, `start.bat`, `status.bat`, `stop.bat`, `diagnose.bat`, `collect_logs.bat`을 확인했다. PATH에서 Docker, 시스템 Python, Node.js/npm, PostgreSQL 도구를 제외해도 동봉된 Python 3.14.11과 PostgreSQL 17.12로 Mock/빈 프로필을 각각 기동했다. DB 재시작 영속성과 실패 시 로그 생성을 확인했다. 이 Windows 호스트에는 VC++ 런타임 DLL이 있었으며, DLL이 없는 Windows 환경은 검증하지 않았다.
- Docker Offline은 개발 Compose와 다른 프로젝트, 포트 및 테스트 볼륨에서 이미지를 오프라인 로드하고 Mock/빈 프로필의 Health, 웹, 진단, 로그 ZIP과 종료를 확인했다. 진단 ZIP은 `diagnosis.json`, `errors.log`만 포함하며 민감 경로와 합성 테스트 식별자 누출이 없었다. 테스트 전용 컨테이너와 볼륨만 제거했다. 기존 개발용 Compose, DB 및 이전 Docker 볼륨은 유지했다.
- Offline Dev ZIP 6,684개 파일의 `FILES.sha256`과 현재 소스 66개 파일의 일치를 확인했다. 격리 경로에서 wheelhouse 기반 Python 설치와 `pip check`, Pytest 68개, `npm ci --offline`, TypeScript 및 Production Build를 통과했다. npm의 esbuild 설치 스크립트 허용 목록 경고는 있었지만 빌드는 성공했다.
- STEP 3-1 당시 v0.1.0 기준 소스/문서로 세 패키지를 재생성하고 ZIP 내부 해시와 외부 `SHA256SUMS.txt`를 재검증했다. 이 산출물에는 STEP 4 변경이 없다. 실제 QRadar, 실제 메일, VDI 보안 정책·재부팅 및 백업 복원은 검증하지 않았다.
