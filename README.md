# QRadar Response Manager

## v1.0.0-rc.1 · 사내 검증 후보

내부정보 유출 의심 탐지를 담당자가 검토하고 대상자에게 설명을 요청하는 업무를 지원한다. 사내 운영 전환과 GitHub 공개는 보류 중이다. 아래 이전 단계 기록은 당시 동작을 설명한다.

![합성 사용자별 검토 화면](docs/mock-review.png)

### 구성과 흐름

React·TypeScript → FastAPI → SQLAlchemy·PostgreSQL 17. Windows에서는 내장 서버를 사용하며 Linux에서는 Nginx가 HTTPS를 처리한다. QRadar REST API와 AQL은 읽기 전용으로 사용한다. Java Worker는 승인된 JDBC 드라이버만 로드한다.

1. 담당자가 수동 조회를 승인하거나 관리자가 수집 일정을 설정한다.
2. 로그소스와 설명으로 시스템·정책을 찾고 정책별 Raw와 Summary를 대상자별로 나눈다. 새 사용자는 기존 설정을 재사용한다. 동일 Offense의 후속 이벤트는 자동 갱신하지 않는다.
3. 검토 대기에서 요청 여부를 결정한다. 정책별 메일과 Excel 양식이 적용된다. 담당자가 주소와 내용을 확인하고 승인한 건만 별도로 발송한다.
4. 담당자가 Outlook 회신을 확인하고 소명 내용·검토 의견을 기록한다. 완료 이후에도 승인본과 첨부 원본을 조회할 수 있다.

### 시작하기

주 메뉴는 대시보드, 탐지 관리, 소명 관리, 정책 및 템플릿, 환경 설정, 운영 관리 6개 그룹이며 관리자 기준 25개 항목이다. 운영 관리 → 시스템 진단 및 로그에서 QRadar API와 오류 기록을 조회한다. 소명 통합 목록의 단계 탭과 전체 · 상세 검색에서 같은 건을 확인한다. 환경 설정 → SMTP 설정에서 발신자와 허용 범위를 관리한다. 수신자 주소록은 없으며 To와 CC를 건별로 입력한다.

수집 이력은 수집·매핑·Raw AQL·Summary AQL·대상자 분리·소명 생성 상태를 기록한다. 단일 서버에서 한 번에 한 작업을 실행한다. 같은 QRadar 원본의 Offense ID를 중복 저장하지 않는다. 인스턴스별 DB를 분리하고 같은 ID의 후속 이벤트를 자동 반영하지 않는다. 작업 실행 이력에서 실패 항목을 선택해 재처리한다. 완료 Raw를 보관한 작업은 설정이 일치할 때 재사용한다. 자동 병합은 꺼져 있으며 동일 시스템·정책·대상자의 검토 대기 건만 담당자가 묶는다.

Windows ZIP은 별도 빈 폴더에 풀고 PowerShell에서 .\start.bat -Mock을 실행한다. 처음 로그인할 때 data/setup-mock.key의 일회용 값과 새 관리자 암호를 입력한다. 종료는 .\stop.bat -Mock이다. [공개용 Mock 실행](docs/MOCK_QUICKSTART.md)과 [Linux 설치](docs/DEPLOYMENT.md)를 참고한다.

기본 발송과 예약 수집은 꺼져 있다. 서버에서 역할, 세션, 변경 요청 헤더, 대상자 매핑과 승인본을 검사한다. [보안 제약](SECURITY.md), [검증 범위와 테스트 결과](docs/HANDOVER.md), [사내 점검](docs/COMPANY_VALIDATION_GUIDE.md)을 먼저 확인한다.

## 이전 단계 기록

IBM QRadar 탐지 이벤트를 바탕으로 대상자별 소명 요청 메일과 Excel 상세자료를 준비하는 보안 담당자용 웹 시스템이다. 담당자가 수신자와 내용을 검토하고 명시적으로 승인하면 발송하고, 이후의 소명 처리까지 추적하는 것을 목표로 한다.

**STEP 6 · 2026-12-14**  최우선 목표는 내부정보 유출 소명 메일 자동화와 이력 관리다. [로드맵](docs/ROADMAP.md)에 따라 수집·분류와 제한된 Mock AQL을 먼저 검증한다. [연동 안내](docs/QRADAR_INTEGRATION.md)에서 Description 매핑, 재분류와 사내 확인 항목을 확인한다. 신규 메일·소명 업무는 12월 15일 이후, JDBC 후속 작업은 개발 후반부로 이관한다.

**STEP 3**에서는 업무 시스템, 로그소스, 정책, 룰 매핑, 탐지 예외, 가상 명단, Mock 탐지 건과 대상자별 로그를 PostgreSQL에 저장한다. 수집 결과는 [탐지 현황](http://127.0.0.1:5173/detections)과 [소명 처리](http://127.0.0.1:5173/responses)에서 확인한다. 업무 양식, 승인과 발송은 후속 단계다.

**STEP 3-1**에서 [API 연동 설정](http://127.0.0.1:5173/integrations)에 Mock 및 Real 수동 시험, 응답 구조와 정책 필드 미리보기, 로그소스·룰 비교와 선택 등록을 추가했다. [QRadar 연동 시험 안내](docs/QRADAR_INTEGRATION.md)에 준비 절차와 복귀 방법을 정리했다. 실제 운영 콘솔과의 호환성은 현장에서 확인해야 한다.

**STEP 4**에서는 탐지 현황에서 QRadar Offense를 미리 보고 명시적으로 승인한 뒤 수집하는 공통 파이프라인을 구현했다. Mock과 Real은 기존 분류·정책별 대상자 식별 및 AQL 로그 수집 흐름을 사용하고, 작업 결과와 Trace ID를 기록한다. Real 경로는 합성 HTTP 응답으로만 검증했으며 운영 QRadar 호환성은 확인하지 않았다.

**STEP 4-1**에서는 소명 목록과 이력에 KST 날짜 범위, 빠른 기간, 복합 검색, 정렬을 추가했다. 탐지일, 실제 요청일, 완료일 및 상태 변경일을 구분하며, 과거 이력이 없는 날짜는 복원하거나 만들어내지 않는다. 메일 발송이 구현되기 전까지 소명 요청일은 비어 있다.

**STEP 5**에서는 메일·요약·Excel 템플릿의 버전 관리와 공통/시스템/정책 매핑, 대상자별 미리보기 및 XLSX 다운로드를 제공한다. 대상자 매핑과 로그 연결을 매번 확인하고 메일 HTML과 Excel 수식 입력을 안전하게 처리한다. 메일 내용은 미리보기만 제공하며 발송하지 않는다.

**인수 시점의 연동 구현** QRadar 연결 점검을 저장된 Real Console 주소로 제한하고, 지원 API Version 선택과 검토 확인형 마스킹 진단 내보내기를 추가했다. Ariel 진단은 Offense와 정책을 읽어 실제 실행 AQL, 대상, 로그소스, 기간, 건수와 Timeout을 먼저 보여주고, 2분 내 명시적으로 승인한 1회 요청만 검색한다. 확인 시 정책·연동 설정·Offense 범위를 다시 검증하며 직접 검색 API 우회는 차단한다. 이 흐름은 Mock과 모의 HTTP로만 검증했고 실제 QRadar에는 접속하지 않았다. 인사정보 설정 영속화, 승인 Driver registry, 별도 JVM Worker, ID·이름·이메일 필드 매핑, 검토형 staging·명시적 반영과 동기화 이력도 구현하고 합성 JDBC 응답으로 검증했다. 조회 미리보기는 결과 컬럼과 건수만 반환하며 비밀번호는 백엔드 메모리에만 유지한다. 로그인/역할 기반 관리자 권한과 staging 자동 만료 정책이 없어 실제 JDBC 시험은 기본 비활성화이며 실제 회사 DB에 연결하지 않았다. 메일 편집기, SMTP 승인·발송은 미완료다. [JDBC 안내](docs/HR_JDBC.md)와 [인수인계 문서](docs/HANDOVER.md)를 참고한다.

Windows x64 폐쇄망 반입은 [오프라인 실행 안내](deploy/README_OFFLINE.md)에 따라 진행한다. Portable은 기존 개발용 Compose와 별도 DB를 사용한다.

> **현재 범위:** 실제 수집은 담당자가 미리보기와 명시적 확인을 거쳐 수동 실행해야 한다. 자동 수집은 없다. 실제 QRadar 접속과 메일 발송은 수행하지 않았다. 템플릿과 대상자별 미리보기는 구현했지만 승인·발송은 후속 개발 범위다. STEP 4 전 단계에서 검증한 오프라인 패키지에는 STEP 4 이후 코드가 포함되지 않았다.

### 소명 진행 관리

[대시보드](http://127.0.0.1:5173/)에서 전체 기간의 소명 통계를 누르면 [소명 처리](http://127.0.0.1:5173/responses) 목록에 해당 조건이 적용된다. 대상자나 상태를 눌러 변경할 상태와 사유, 소명 내용, 검토 의견을 저장한다. 완료 건은 **재오픈 → 소명 저장**으로 다시 진행한다. 체크박스를 선택하면 여러 건의 상태를 한 번에 변경할 수 있다. [소명 이력](http://127.0.0.1:5173/history)에서 변경 기록을 확인한다.

소명 진행 상태는 QRadar에 영향을 주지 않는다. 현재 메일 발송 기능은 없으며 실제 요청일은 임의 기록하지 않는다. 기존 DB는 Compose 시작 시 Alembic 마이그레이션을 적용한다. 진행 상태의 원칙은 [STEP 3 안내](docs/STEP3.md#progress)에, 날짜 검색과 보존 규칙은 [로드맵](docs/ROADMAP.md)에 정리했다.

### 내부망 메일 및 네트워크 경계

운영은 내부망·폐쇄망을 전제로 하며 애플리케이션의 인터넷 직접 연결을 허용하지 않는다. Microsoft Graph, Outlook API, Microsoft 365 OAuth 및 메일함 접근은 범위에서 제외한다. 후속 단계에서 기존 사내 SMTP Relay를 연결할 때 Host, Port, 인증 방식, TLS, From, CC, BCC, Reply-To를 설정할 계획이다. 개발 시에는 Mock과 Mailpit만 사용한다. 대상자는 기존 Outlook에서 회신하고 담당자가 Outlook에서 확인한 뒤 플랫폼에서 상태와 검토 결과를 직접 등록한다. 자동 회신 수집은 없다.

메일 제목에는 템플릿 변수 `{{case_id}}`를 사용할 수 있다. 현재 미리보기 식별자는 `QRM-{offense_id}-{subject_id}` 형식이다. 웹 글꼴과 정적 자산은 패키지에 포함되며 외부 CDN, 폰트, JavaScript 및 API를 사용하지 않는다.

## STEP 3 시연 순서

1. **정책 관리 → 업무 시스템 관리**에서 캔디탑스와 캔디모바일을 확인한다. [로그소스 관리](http://127.0.0.1:5173/sources)에서 수집 ID와 시스템, 행위 유형을 연결한다.
2. **탐지 정책 관리 → 수정**에서 소스와 직접 연결 룰, 소명내역, 대상자 식별 방식과 AQL을 설정한다. 캔디모바일 고객정보 과다 조회 정책은 테스트 Offense ID `8004`, User ID `demo-a`로 변수 미리보기와 Mock 실행을 시험할 수 있다.
3. **탐지 현황 → 통합 시연 21건 → Mock QRadar 탐지 수집**을 선택한다. 기본 선택인 기존 시연은 7001~7005만 조회한다. 시연 범위는 수집 요청에 적용되며 조회 목록에는 이전에 수집한 건도 남는다.
4. [#7001 상세](http://127.0.0.1:5173/detections?offense=7001)에서 대상자 이름을 선택한다. 초기 명단에서 A는 2건, B는 1건이다. C는 이메일 누락, D는 후보 중복으로 주소를 확정하지 않는다. **임직원 명단 → Excel 업로드**는 합성 .xlsx 파일만 사용한다. 명단을 전체 교체하고 현재 소명 대상자에 다시 적용한다.
5. [#8006](http://127.0.0.1:5173/detections?offense=8006)에서 동일 사용자의 두 정책을 비교하고 [#8015](http://127.0.0.1:5173/detections?offense=8015)에서 기본 룰을 제외한 업무용 룰만 처리되는지 확인한다.
6. **탐지 현황 → 제외 이력**에서 기본 Notification과 기본 Offense의 사유를 확인한다. [탐지 예외 관리](http://127.0.0.1:5173/exceptions)에서 직접 지정할 수 있다. 운영 환경의 기본 탐지 식별 조건은 아직 정해지지 않았다.

세부 API와 시연용 판단 기준은 [STEP 3 안내](docs/STEP3.md)를 참고한다.

## 빠른 시작

Windows PowerShell에서 저장소 루트로 이동한다. Docker Compose와 로컬 독립 실행 중 하나를 선택한다. 두 방식은 기본 포트가 같다.

| 용도 | 기본 주소 |
| --- | --- |
| 웹 콘솔 | [http://127.0.0.1:5173](http://127.0.0.1:5173) |
| 백엔드 상태 확인 | [http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health) |
| FastAPI 문서 | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| PostgreSQL 17 | `127.0.0.1:55432` (Compose 전용) |

### Docker Compose로 통합 실행

Docker Desktop의 Linux 컨테이너 엔진을 시작한 뒤 실행한다. 기본값으로는 별도의 환경 파일이 필요 없다.

```powershell
docker compose up -d --build --wait
docker compose ps
Invoke-RestMethod -Uri http://127.0.0.1:5173/api/v1/health
```

웹 콘솔에 접속해 상단의 **API 연결됨** 표시를 확인한다. 시작 직후 연결이 지연되면 상태 표시를 눌러 다시 확인할 수 있다. 소스 변경을 컨테이너에 반영하려면 위 빌드 명령을 다시 실행한다.

로그 확인과 종료 명령은 다음과 같다. 종료해도 PostgreSQL의 명명된 볼륨은 유지된다.

```powershell
docker compose logs --tail 50
docker compose down
```

### 로컬 독립 실행

개발 환경은 Python 3.14와 Node.js 24 또는 26, npm을 기준으로 한다. 로컬 서버를 사용할 때는 전체 Compose를 먼저 종료하고 루트에서 아래 명령으로 PostgreSQL만 시작한다. 전체 Compose로 실행하면 마이그레이션과 초기화가 자동으로 진행된다.

```powershell
docker compose up -d --wait postgres
```

**터미널 1에서 백엔드 실행**

```powershell
Set-Location backend
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m app
```

**터미널 2에서 프런트엔드 실행**

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

최초 설치 이후에는 각 디렉터리에서 마지막 명령만 실행한다. 의존성이나 스키마가 변경되면 설치와 마이그레이션을 다시 실행한다. 종료할 때는 각 터미널에서 **Ctrl+C**를 누르고 루트에서 `docker compose down`으로 DB를 종료한다.

### 환경 설정과 포트 충돌 확인

실행 전에 저장소 루트에서 사용 중인 포트를 확인한다. 결과가 있으면 기존 프로세스를 유지한 채 이 프로젝트의 포트를 변경한다.

```powershell
Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 5173, 8000, 55432 }
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
```

선택적으로 루트의 `.env`에서 `FRONTEND_PORT`, `BACKEND_PORT`, `POSTGRES_PORT`와 `LOG_LEVEL`을 변경한 뒤 재시작한다. 로컬 Vite는 `/api` 요청을 설정된 백엔드 포트로 전달한다. Compose 내부에서는 `http://backend:8000`으로 전달한다. 호스트 주소와 테스트 URL에는 변경한 포트를 사용한다.

`QRADAR_MODE`의 기본값은 `mock`이다. `real`은 연결 진단 및 화면에서 명시적으로 승인한 수동 수집에만 사용한다. 자동 수집은 실행하지 않는다. `POSTGRES_*`의 예시 값은 로컬 개발 전용이다. 실제 인증정보를 사용하지 않는다. 이 구성에는 인증 기능이 없으며 웹과 API는 로컬에서만 사용한다.

### STEP 4 수동 Offense 수집

**탐지 현황 → QRadar 수동 수집**에서 조회 시간과 선택적 Offense ID를 입력하고 미리보기를 실행한다. Offense 목록과 분류 결과를 검토해 수집 대상을 선택한 다음, 별도 확인 단계에서 승인해야 수집이 시작된다. 진행 상태, 성공·실패·중복·제외·미분류 건수와 Trace ID를 화면에서 확인한다. 미리보기는 민감한 원본 필드를 반환하지 않는다. 재수집은 기존 소명 상태와 담당자 의견을 덮어쓰지 않는다.

개발 환경의 로그 기본 경로는 실행 데이터 경로의 `logs` 폴더다. 로컬 백엔드는 기본적으로 `backend\data\logs`; Windows Portable은 `portable.json`의 `data_root\logs` (기본 `data\logs`)에 기록한다. 장애 분석은 해당 요청의 Trace ID와 `collection.log`, `aql.log`, `error.log`를 함께 확인한다. 진단 ZIP 생성과 반출 시에는 [장애 대응 안내](docs/TROUBLESHOOTING.md)의 민감정보 확인 절차를 따른다.

### 테스트

로컬 의존성 설치 후 저장소 루트에서 실행한다. 브라우저 테스트는 설치된 Google Chrome을 사용한다. 기본 브라우저 테스트는 격리된 테스트 API와 Vite 서버를 별도 포트에서 띄우며 기존 Compose 서버나 DB를 재사용하지 않는다.

```powershell
.\backend\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:workflow
```

- `GET /api/v1/health`는 정상일 때 HTTP 200과 `{"status":"ok"}`를 반환한다. API 프로세스만 확인하고 DB, QRadar, 메일 서버에 접속하지 않는다.
- 웹은 연결 상태를 30초마다 확인한다. 백엔드를 중지해도 기본 화면은 유지되고 연결 실패 상태가 표시된다.
- `test:workflow`는 별도 로컬 포트 18131, 18132와 메모리 DB를 사용한다. 임직원 명단 교체와 정책 편집은 시연 DB에 영향을 주지 않는다.
- 대시보드는 DB의 소명 통계와 탐지 목록을 사용한다. 수집용 가상 응답은 `backend/app/qradar/mock.py`에서 관리한다. 실제 HTTP 어댑터는 `backend/app/qradar/live.py`에 있다.
- `npm.cmd --prefix frontend run test:postgres`는 **실행 중인 Mock Compose DB에 시연 데이터를 추가**한다. 시스템 가상 별빛포털, 로그소스 9601, 룰 9651, 정책 및 Offense 960001을 웹에서 등록한다. 재시작 후 등록을 생략하려면 PowerShell에서 `$env:VERIFY_ONLY='1'`을 지정하고 같은 명령을 실행한다. 검증 후 `Remove-Item Env:VERIFY_ONLY`로 해제한다.
- 인수 전 STEP 6 AQL 승인 흐름 검증: Backend 전체 Pytest **91 passed, 10 skipped**(JDK가 필요한 테스트). 기본 브라우저 **7 passed**, TypeScript 검사와 Production Build 통과. 격리된 Mock/SQLite와 모의 HTTP만 사용했다. 별도 업무 흐름 브라우저 테스트는 포트 18131 사용 중으로 실행하지 않았고 해당 프로세스는 건드리지 않았다. 실제 PostgreSQL 운영 마이그레이션, QRadar, SMTP Relay 및 Mailpit은 검증하지 않았다. 상세는 [인수인계](docs/HANDOVER.md)를 참고한다.
- 주요 코드는 `backend/app/api/v1`, `backend/app/core`, `frontend/src/components`, `frontend/src/pages`에 있다. 메뉴와 경로는 `frontend/src/navigation.ts`에서 관리한다.

## 소명자료 미리보기 · STEP 5

템플릿 메뉴에서 메일·요약·Excel 템플릿을 공통, 시스템별 또는 정책별로 관리하고 버전 이력을 확인한다. 수집 완료된 소명 건에서 유효한 수신자 매핑과 대상자 전용 로그를 재검증한 후 메일 제목·본문, 요약, Excel 미리보기를 확인하고 XLSX를 다운로드할 수 있다. 제목 식별자는 `{{case_id}}`를 사용한다.

현재 메일은 미리보기만 지원하며 수정 초안, 승인, 발송은 구현하지 않았다. 시연과 테스트는 Mock QRadar 및 합성 데이터만 사용하고 실제 QRadar·SMTP에 연결하지 않는다. 실제 업무 양식과 집계 기준은 확정 전까지 미정이며, 격리와 출력 대조 기준은 [로드맵](docs/ROADMAP.md)에 정리했다.

## 후속 업무 흐름 · 메일 승인과 발송

1. 탐지 이벤트를 수집하고 QRadar 룰을 서비스와 정책에 연결한다.
2. 정책의 AQL과 필드 설정으로 원본 로그를 조회하고 대상자별로 분리한다.
3. 현재 구현된 템플릿으로 대상자별 메일·요약 미리보기와 Excel 자료를 만든다.
4. 후속 단계에서 담당자가 초안을 검토하고, 승인된 버전만 내부 SMTP Relay로 전송한다.
5. 발송 당시 내용과 파일, 처리 결과 및 소명 이력을 보존한다. 이 단계에서는 Outlook 회신을 수동 확인하며 메일함을 자동 조회하지 않는다.

## 문서 안내

| 문서 | 확인할 내용 |
| --- | --- |
| [작업 지침](AGENTS.md) | 작업 범위, 가상 데이터 원칙, 검증과 Git 규칙 |
| [요구사항](docs/REQUIREMENTS.md) | 기능별 수용 기준과 결정이 필요한 업무 규칙 |
| [인수인계](docs/HANDOVER.md) | 현재 구현, 검증 결과, 미검증 항목과 다음 작업 |
| [QRadar 연동 안내](docs/QRADAR_INTEGRATION.md) | 수동 수집 경계와 승인된 현장 시험 절차 |
| [아키텍처](docs/ARCHITECTURE.md) | Mock 경계, 데이터 흐름, 검증과 승인 절차 |
| [로드맵](docs/ROADMAP.md) | 첫 시연 시나리오, 단계별 산출물과 완료 조건 |
| [데이터베이스 설계](docs/DATABASE_DESIGN.md) | 개념 모델, 관계, 무결성 제약과 발송 기록 |
| [화면 설계](docs/UI_DESIGN.md) | 미리보기 구성, 오류 표시, 향후 관리 화면 |

## 개발 환경과 기술 스택

| 영역 | 사용 기술 |
| --- | --- |
| 개발 환경 | Windows, PowerShell, VS Code |
| 백엔드 및 연동 | Python, FastAPI, HTTPX |
| 프런트엔드 | React, TypeScript, Tailwind CSS |
| 데이터 저장 및 변경 관리 | PostgreSQL, SQLAlchemy, Alembic |
| 문서 및 템플릿 | openpyxl, Jinja2 |
| 테스트 및 실행 환경 | Pytest, Docker Compose |

실제 메일 양식, Excel 양식, 원본 필드, 집계 기준 등은 [미확정 사항](docs/REQUIREMENTS.md#decisions)으로 관리한다. 위 기술 스택에는 후속 작업에서 도입할 기술도 포함한다.

### 폐쇄망 장애 진단

Windows 및 Docker 오프라인 배포판의 진단 스크립트와 로그 해석은 [장애 대응 안내](docs/TROUBLESHOOTING.md)를 따른다. 웹 화면은 시스템 관리 → 시스템 진단 및 로그에서 연다.
