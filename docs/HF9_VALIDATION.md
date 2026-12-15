# RC.2 Hotfix 1~9 검증 기록

2026-12-15 · Windows x64 · 기준 v1.0.0-rc.1 ced6df9 · feature/qrm-hf9-integration · 최초 검증 시점은 커밋 전

인수인계 자료 SHA-256 95개와 변경표의 실행본 파일을 대조했다. RC.1 누적 비교를 사용했다. 기존 버전 모듈을 유지하고 보조 HTML 경로는 React 라우트로 구현했다. 배포본 JS와 패치 파일은 포함하지 않았다. 아래 파일은 backend/app, frontend/src/pages 기준이며, 공통 회귀는 backend/tests/test_rc2.py의 64개 시험을 포함한다.

| 구분 | 반영 위치 | 검증한 동작 | 미검증 또는 제한 |
| --- | --- | --- | --- |
| HF1 | aql.py, collection.py, qradar/inspect.py, Catalog.tsx | 사용자 ID·이름·소스·룰·필드 누락 및 혼입 차단 | 실환경 속성 |
| HF2 | collection.py, api/v1/rc2.py, AdminTools.tsx | 같은 기간의 근거 14건과 전체 33건, 근거 누락·빈 결과 거부 | 실제 콘솔 비교 |
| HF3 | materials.py, api/v1/templates.py, ExcelSettings.tsx, Reviews.tsx | 부서 자동·수동 지정, 정책·건별 Excel 별명·순서·KST와 건수 | 업무별 양식 확정 |
| HF4 | catalog.py, api/v1/catalog.py, Catalog.tsx | 저장 전 가상 대상 검증, 생성·수정 및 재조회 | 실제 권한 |
| HF5 | aql.py, catalog.py, Catalog.tsx | 전용 소스 전체 일치와 혼합 소스 행위 조건 검사 | 전용 여부 현장 결정 |
| HF6 | api/v1/rc2.py, AdminTools.tsx | 승인 이력 차단, 재조회 실패 시 원본 보존, 성공 시 초안 유지 | 이전 Raw 복구는 백업 필요 |
| HF7 | roster.py, materials.py, Employees.tsx, HrIntegration.tsx | 직급 제외, KST 탐지일·탐지정책·탐지건수 집계 | 기존 발송본 유지 |
| HF8 | access.py, api/v1/catalog_sync.py, operations.py, reviews.py, Responses.tsx, AdminTools.tsx | 역할·세션·실패 제한, 감사 내보내기, 단계별 선택과 일괄 처리, ZIP, 동기화 실패 시 부분 등록 차단 | 실환경 NTP·감사 보존 정책 |
| HF9 | api/v1/mail.py, smtp.py, aql.py, Reviews.tsx | 동일 업무일 중복, 수동 주소 근거, Message-ID, 변경 차단, 최소 열, 자정과 지연 수신 | SMTP 실제 배달·Outlook |

## 검증 환경과 결과

- Python 3.14 환경에서 pytest 219건과 하위 검사 12건 통과. 로컬 Mailpit 1건은 발송 금지로 제외했다. Starlette TestClient의 httpx 사용 중단 예고 경고 1건이 있다. 가상 JDBC Driver 시험에만 로컬 JDK를 사용했다.
- test_hf9_flow.py에서 실제 로그인 검사를 거친 뒤 격리 SQLite와 합성 QRadar로 A와 B, 같은 날 중복된 A를 생성했다. 근거 14건이 전체 33건에 포함되고 요약 33건과 Excel 33행이 일치했다. 헤더 포함 34행이다. 두 대상의 ZIP 내 파일과 승인 첨부에서 열 마스킹과 분리를 확인했다. 승인 후 표시되지 않는 원본 값이 변경되면 전송을 차단했다. 메모리 SMTP 대역의 DATA 호출은 1회이고 수락 후 소명 진행으로 이동했다. 예시 건수는 운영 임계치가 아니다.
- test_dispatch.py로 부분 수락, 타임아웃, 중복 클릭과 첨부 무결성을 확인했다. test_reviews.py로 템플릿 재적용과 건별 데이터 격리를 확인했다.
- TypeScript 검사와 Vite production 빌드 통과. Chrome Playwright 기본 19건과 업무 흐름 13건 통과. zhf9.spec.ts는 AQL 승인, 보안 정책, 동기화, 감사 다운로드, 정책별·건별 열, 전일 배치, ZIP과 일괄 제외를 확인한다.
- Windows Portable은 새 디렉터리에 풀어 무결성, Mock 사전 점검과 기동, 로컬 PostgreSQL 재시작 후 설정·초안 보존을 확인했다. 배포 파일의 해시는 별도 SHA256SUMS.txt를 따른다.
- GitHub 반영 전 같은 소스에서 pytest 219건, Chrome 32건, TypeScript와 Vite 빌드를 다시 통과했다. 로컬 Mailpit 1건은 동일하게 제외했다. 빌드 입력 127개가 SOURCE.sha256과 일치했고 새로 빌드한 웹 파일 96개도 검증 ZIP과 바이트 단위로 일치했다.

## 보류 범위

실제 QRadar·SMTP·JDBC·Outlook, 운영 DB, Linux 재빌드, 사내 VDI 및 외부 공개를 검증하지 않았다. RC3 신규 기능, 월간 보고, VPN, HR 본연동은 포함하지 않는다. 동일 업무일의 자동 병합·추가 발송은 제공하지 않는다. 승인본 재검토와 복구 절차는 HANDOVER.md에 정리했다.
