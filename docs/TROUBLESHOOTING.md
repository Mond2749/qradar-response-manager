# 폐쇄망 장애 대응 안내

## v1.0.0-rc.2-hotfix.9

| 증상 | 대응 |
| --- | --- |
| 정책 검증 실패 | 사용자 식별 방식, Offense Source, 반환 열과 사용자 조건을 확인한다. 혼합 소스는 행위 필터가 필요하다. 전용 여부는 선택 소스 변경 후 다시 확인한다. |
| 범위 누락 또는 조회량 초과 | Content-Range와 완료 건수, 페이지 누락, 조회 상한과 실제 반환 필드를 확인한다. 일부 응답으로 등록하지 않는다. |
| 전일 배치 조회 실패 | 연결 상한을 1,440분과 지연 수신 분의 합 이상으로 설정한다. devicetime과 수신 일시의 자정 경계를 확인한다. |
| 자료 갱신 거부 | 연결 환경·정책·초안 버전과 승인 이력, 묶음을 확인한다. 기존 자료를 백업하고 다시 미리 본다. |
| Excel 열이 하나뿐임 | 기본 출력이다. 정책별 또는 건별 열을 지정하고 첨부의 마스킹·행 수를 확인한다. |
| 승인 차단·전송 확인 필요 | 명단과 실제 주소, 동일 업무일 기존 건, 원본 변경 여부를 확인한다. 기존 승인본은 취소 후 다시 승인한다. 결과가 불명확하면 Message-ID와 서버 기록을 확인할 때까지 재발송하지 않는다. |
| 재시작 뒤 예약 보류 | 연결 정보와 토큰을 다시 확인한다. 보안 정책은 DB에 남고 실패 횟수와 세션·SMTP 설정은 초기화된다. |

## v1.0.0-rc.1

- 로그인 401은 재인증, 403은 권한·동일 출처·허용 호스트를 확인한다. 최초 생성 시 서버 데이터 디렉터리의 해당 프로필 setup 키를 확인한다. 로그인 시도 제한은 5분이다.
- 수집 실패는 운영 관리의 Trace ID와 단계, 최근 성공 구간을 확인한다. 동일 ID를 신규 건처럼 재등록하지 않는다.
- 발송 실패는 수신 매핑, 도메인, 마스킹, 첨부 용량, 승인 버전을 대조한다. 전송 확인 필요는 서버 로그 확인 전 재전송하지 않는다.
- 복원은 서비스를 중지하고 현재 백업을 먼저 검증한 뒤 별도 DB로 진행한다.

## 이전 단계 기록

인터넷이 없는 Windows x64 환경에서 ZIP을 모두 푼 뒤 실행 폴더의 PowerShell에서 아래 명령을 사용한다. 문제가 발생한 시간과 화면의 오류 코드, 요청 추적 ID를 먼저 기록한다. 실행을 반복하기 전에 최초 오류부터 확인한다.

2026-12-13 검증에서 Portable의 정상/실패 기동, 프로필 분리, 진단 및 로그 ZIP 생성을 확인했다. Docker Offline도 별도 테스트 프로젝트에서 Mock/빈 프로필과 로그 수집을 통과했다. 실제 QRadar, 운영 VDI 보안 정책, 재부팅 후 데이터 보존과 백업 복구는 검증하지 않았다. 오류 재현 시에도 실제 시스템에 연결하지 말고 합성 데이터만 사용한다.

위 Portable/Docker Offline 시험은 STEP 4 전 v0.1.0 패키지 기준이다. 현재 STEP 4 소스 변경은 오프라인 패키지에 포함되어 있지 않다. 새 패키지 검증 전까지는 기존 배포 ZIP으로 수동 QRadar 수집을 시도하지 않는다.

## 첫 3분에 확인할 사항

```powershell
.\status.bat -Mock
.\diagnose.bat -Mock
Get-Content .\data\logs\error.log -Encoding UTF8 -Tail 10
.\collect_logs.bat -Mock
```

- 가상 시연 프로필만 `-Mock`을 붙인다. 빈 DB로 기동한 경우 네 명령에서 모두 생략한다. 이미 실행 중인 프로필이 다른지 확인한다.
- 실행 파일 경로가 아닌 데이터 경로는 `portable.json`의 `data_root`를 따른다. 기본값은 실행 폴더의 `data`다. 이 문서의 경로와 포트도 변경한 값으로 읽는다.
- 서버가 꺼져 있어도 진단과 수집이 가능하다. 이때 DB 연결과 Health는 미실행으로 표시된다. `diagnose`는 실패 항목이 있으면 종료 코드 1을 반환한다. `collect_logs`의 성공은 자료 생성에 성공했다는 의미다.
- 압축을 푼 원본의 `FILES.sha256`과 필수 파일을 대조한다. 운영자가 수정하는 portable.json은 제외한다. 개발판에서 코드를 바꾸면 무결성 차이가 발생할 수 있다. 배포본 자체의 신뢰 여부는 반입 전 별도로 보관한 SHA256SUMS.txt와 대조한다.
- Windows 실행 스크립트는 CMD와 Windows PowerShell, 내장 Python을 사용한다. 정책상 프로세스 시작 자체가 차단되거나 디스크 쓰기가 불가능하면 로그가 생성되지 않을 수 있다. 열린 PowerShell 창에서 직접 명령을 실행해 표시되는 오류와 `$LASTEXITCODE`를 확인한다.

## 로그 읽는 법

`data/logs`에 UTF-8 JSON 한 줄씩 추가한다. 파일 시각은 UTC, 웹 시각과 날짜 필터는 브라우저의 현지 시간이다. `trace`는 한 요청 또는 실행의 공통 ID이고 `search_trace`는 개별 검색 ID다. 같은 장애가 단계별 파일과 error.log에 함께 남을 수 있다. `state`의 BEGIN은 시작, OK는 성공, FAIL은 실패다. `exit`는 단계 종료 코드다.

| 파일 | 용도 |
| --- | --- |
| startup.log | 기동과 종료 순서, 실패 단계와 종료 코드 |
| preflight.log | 필수 파일, DLL, 포트, 무결성, 사전 점검 |
| backend.log | Backend 시작, Health 및 API 상태 |
| frontend.log | 화면 파일, 브라우저 로딩과 통신 오류 |
| postgresql.log | 전용 DB 초기화, 기동, 접속 결과 |
| migration.log | Alembic 적용 및 시연 초기 데이터 준비 |
| qradar_api.log | 경로 형식, 메서드, API 버전, 응답 코드, 소요 시간, 건수 |
| aql.log | 정책, 검색 상태와 시간, 혼입·필드 검증, 취소 및 정리 |
| collection.log | 수동 Offense 수집 미리보기, 작업 시작·완료·실패와 Trace ID |
| workflow.log | 수집, 소명 상태 변경 등 업무 요청의 결과 |
| error.log | 모든 모듈의 ERROR 모음 |

```powershell
Get-Content .\data\logs\startup.log -Encoding UTF8 -Tail 30 | ConvertFrom-Json | Format-Table time,code,state,exit,cause,trace
Get-ChildItem .\data\logs\*.log | Select-String -SimpleMatch '여기에-추적-ID-입력'
```

웹에서는 **시스템 관리 → 시스템 진단 및 로그**를 연다. 파일·레벨·날짜·검색어를 선택하면 회전 백업을 포함해 최신 일치 항목 최대 300건을 표시한다. 메시지를 펼치면 상세 필드를 볼 수 있다. 복사와 다운로드는 화면에 표시한 마스킹 결과에만 적용한다. API 응답의 X-Request-ID도 같은 요청을 찾는 데 사용할 수 있다. TCP와 HTTPS는 마지막 수동 점검 대상의 결과다. API 인증·버전·검색은 현재 연동 설정에서 수동 시험한 결과다. Mock 성공은 운영 연결을 보증하지 않는다.

Windows는 프로그램을 종료하고 portable.json에서 `log_level`, `log_max_mb`, `log_backups`를 변경한다. 기본값은 INFO, 파일당 10 MiB, 백업 5개이며 1~100 MiB와 1~20개 범위를 지원한다. 파일은 .1부터 순환하며 재시작 시 유지된다. 프로필은 같은 data_root의 로그를 공유한다. 운영과 시연의 로그도 분리하려면 각 실행 폴더에 별도 data_root를 사용한다. 개발·Docker 실행 환경에서는 LOG_LEVEL, QRM_LOG_MB, QRM_LOG_BACKUPS를 사용한다. DEBUG, INFO, WARN, ERROR 순으로 상세도가 낮아진다. startup.log는 단계 이력을 유지한다. DEBUG의 예외 스택에는 파일명과 줄 번호만 남긴다. 점검 후 INFO로 복귀한다.

## 증상별 조치

| 증상과 코드 | 확인 명령 및 로그 | 원인과 조치 |
| --- | --- | --- |
| 프로그램이 열리지 않음 · CONFIG, FILES, EXEC | `Get-Content .\portable.json -Raw \| ConvertFrom-Json`, `.\diagnose.ps1`, startup.log | 압축 일부 누락, JSON 구문 오류, 쓰기 제한을 확인한다. 승인된 새 경로에 다시 풀고 기존 DB와 config를 보존한다. |
| Python 또는 DLL 오류 · PYTHON, DLL | `.\python\python.exe -V`, `.\preflight.bat`, preflight.log | 내장 Python과 python314.zip, VC++ v14 x64 DLL 또는 확장 모듈 누락을 확인한다. 담당자에게 승인된 런타임 설치를 요청한다. 임의의 DLL이나 시스템 Python을 섞지 않는다. |
| PostgreSQL 기동 실패 · PG_INIT, PG_START, KEY, DB, DB_ERROR | `.\pgsql\bin\postgres.exe --version`, `.\status.bat -Mock`, postgresql.log | 저장 용량, 권한, PostgreSQL 17 여부, 최초 Windows 프로필과 DPAPI 키를 확인한다. DB, postmaster.pid, 암호 파일을 삭제하거나 재초기화하지 않는다. |
| 마이그레이션 실패 · MIGRATE, SEED | `Get-Content .\data\logs\migration.log -Encoding UTF8 -Tail 10`, `.\diagnose.bat -Mock` | DB 접속과 migrations 파일을 점검한다. REVISION은 버전 불일치, CONSTRAINT는 데이터 제약 위반이다. 승인된 백업과 적용 버전을 확인한 뒤 담당자에게 이관한다. 직접 테이블을 변경하지 않는다. |
| 포트 충돌 · PORT, BUSY | `Get-NetTCPConnection -LocalPort 8000,55432 -ErrorAction SilentlyContinue`, startup.log | 기존 실행 상태를 확인한다. 소유한 인스턴스만 stop으로 종료한다. 다른 프로그램이 점유하면 기동 전 web_port와 postgres_port를 서로 다른 빈 번호로 설정한다. |
| 웹 접속 실패 · SERVER, WEB, HEALTH, ASSET, FETCH, CLIENT | `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health`, backend.log, frontend.log | Health 성공 시 브라우저 주소와 www 파일을 확인하고 강력 새로고침한다. 실패하면 이전 PG 및 마이그레이션 단계부터 본다. 서버에 도달하지 못한 브라우저 오류는 서버 로그에 남지 않을 수 있다. |
| QRadar 연결 실패 · DNS, ROUTE, TCP, CONNECT_TIMEOUT | 아래의 명시적 수동 점검, qradar_api.log | DNS, 경로, 방화벽과 송신 허용 여부를 사내 담당자에게 확인한다. 현재 Backend는 직접 연결을 사용한다. 프록시 필수 환경은 승인된 통신 방법을 확인한다. |
| HTTPS 또는 인증서 오류 · TLS, CERT | API 연동 설정의 TCP 및 인증서 점검, qradar_api.log | DNS 이름, 시스템 시간, 인증서 유효기간과 신뢰 체인을 확인한다. 승인된 공개 CA를 적용한다. 사설 키를 복사하거나 SSL 검증을 끄지 않는다. |
| 인증 및 권한 오류 · AUTH, DENIED | API 연동 설정에서 인증 수동 시험, qradar_api.log | 401은 토큰 유효성 및 대상 콘솔을 확인한다. 403은 조회 권한 범위를 관리자에게 문의한다. 헤더와 토큰을 기록하지 않는다. |
| 경로, 버전, 제한 또는 응답 오류 | API 버전 수동 확인, qradar_api.log | NOT_FOUND는 경로와 ID, VERSION은 지원 버전과 형식, THROTTLE은 요청 간격, REMOTE는 서버 상태, JSON은 반환 형식을 확인한다. 반복 호출을 멈춘 뒤 소량으로 재시험한다. |
| AQL 오류 · SEARCH_ERROR, TIMEOUT, MAPPING, MIXED | `Get-Content .\data\logs\aql.log -Encoding UTF8 -Tail 20`, qradar_api.log | 정책과 룰 연결, 조회 기간, 건수, 사용자 및 소스 식별 필드를 확인한다. CANCEL과 CLEANUP 결과를 본다. 혼입 또는 정리 실패 시 자동 처리를 중지하고 담당자에게 이관한다. |
| 수동 Offense 수집 실패 · collection | 화면에 표시된 Trace ID, `collection.log`, `aql.log`, `error.log` | 먼저 같은 Trace ID의 수집 상태와 Offense별 사유를 대조한다. `collection.log`에는 수집 작업 결과, `aql.log`에는 검색·혼입·취소·정리 결과가 남는다. 원본 API 응답이나 AQL 본문을 수집 로그에 붙여넣지 않는다. |
| VDI 정책으로 차단 | `Get-ExecutionPolicy -List`, `Test-Path .\tools\launch.ps1`, startup.log | 허용된 경로, 서명, AppLocker 등 사내 정책과 보안 솔루션 차단 이력을 담당자에게 확인한다. 실행 정책 변경, 차단 해제 및 우회 실행은 하지 않는다. |

추가 원인 값은 ACCESS 권한 문제, DISK 디스크 부족, AUTH 인증 오류, REFUSED 연결 거부, TIMEOUT 지연, DRIVER 모듈 로딩, MISSING 파일 누락을 뜻한다. PostgreSQL 서버 출력, SQL, 하위 도구의 원문 오류는 분석 로그에 복제하지 않는다.

## 승인된 QRadar 통신만 수동 확인

```powershell
.\diagnose.bat -QRadar console.example.invalid
```

예시 도메인을 승인된 Console 호스트로 바꾼다. 토큰 없이 TCP 443과 TLS 검증을 수행한다. 독립 도구는 data/config/ca.pem을 사용하며 웹에 입력한 임시 CA 설정은 웹에서만 적용된다. 주소 옵션을 생략하면 QRadar에 접속하지 않는다. API 시험은 [연동 안내](QRADAR_INTEGRATION.md)를 따른다.

## Docker Offline과 분석 자료

- Docker 엔진이 동작해야 한다. `.\load.bat`으로 이미지를 반입하고 해당 프로필 최초 기동을 시도한 뒤 `.\status.bat -Mock`, `.\diagnose.bat -Mock`, `.\collect_logs.bat -Mock`을 사용한다. 진단용 임시 컨테이너는 서비스 기동이나 이미지 다운로드 없이 실행한다. 서버 중지 시 연결 실패로 표시된다. 호스트의 실행 정책·DLL은 Windows판에서 확인한다.
- Docker는 호스트의 data/logs 및 data/exports를 사용한다. 컨테이너 생성 전 실패는 Compose 콘솔과 `docker compose -p qrm_vdi_mock -f compose.offline.yaml ps -a`에서 확인한다. 빈 프로필은 qrm_vdi_empty를 사용한다. 볼륨 삭제 명령을 실행하지 않는다.
- `collect_logs.bat`은 data/exports/diagnosis-*.zip에 진단 요약과 최근 오류 최대 100건을 저장한다. diagnosis.json과 errors.log 두 파일만 포함한다. 사용자 입력, 호스트명, IP, 경로, 키, 인증서, DB, 원본 응답, 소명자료는 수집하지 않는다. 일반 로그에서도 AQL 본문은 생략하고 표준 형식이 아닌 검색 ID는 해시로 대체한다.
- 자동 외부 전송은 없다. ZIP은 암호화되지 않으므로 승인된 경로에 보관하고 내용과 사내 반출 정책을 재확인한다. 콘솔 원문, 스크린샷, HAR, 전체 로그 폴더를 외부로 보내지 않는다.
