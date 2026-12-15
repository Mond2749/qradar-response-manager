# QRadar Response Manager · 폐쇄망 사용 안내

## 네트워크 및 메일 설계 확정

RC.2 HF9는 대상자별 메일 작성, 승인과 별도 발송을 지원한다. 기본 발송은 꺼져 있다. HF9_VALIDATION.md 및 HANDOVER.md를 우선 확인한다. 아래 STEP 기록은 이전 판에 해당한다. 실제 SMTP 및 인사 DB를 연결하지 않는다. 가상 데이터를 사용하고 개인 전용 로컬 환경에서만 실행한다.

**STEP 6 검증판**은 Windows Portable 전용이다. 개발 PC에서는 기존 오프라인 준비 자료와 깨끗한 QRM_PACKAGE_RUNTIME, 최신 frontend/dist를 준비한 뒤 `python deploy/release.py --step6-portable`로 build/vdi/step6-portable에 생성한다. 아래 과거 세 패키지 검증 결과는 0.1.0 기록이다. 검증판은 별도 경로에 풀고 `start.bat -Mock`으로 시작한다. 실제 사내 연동과 메일 발송은 시험하지 않는다.

**첫 선택은 Windows Portable이다.** Windows x64와 승인된 브라우저가 필요하다. 별도 Python, Node.js, PostgreSQL 설치나 Docker, 가상화가 필요 없다. 설치 프로그램 및 Docker 엔진은 동봉하지 않는다. 관리자 권한 없이 실행하는 구성이다. 사내 반입 허가, 서명 정책, 실행 경로 허용 여부와 사용자의 저장 권한을 먼저 확인한다. 실행 정책을 변경하거나 차단을 해제하는 절차는 제공하지 않는다.

2026-12-13 기준 세 패키지를 별도 테스트 경로에서 검증했다. Windows Portable은 시스템 Python/Node.js/PostgreSQL/Docker가 PATH에 없어도 동봉 런타임으로 동작했고, Docker Offline은 별도 프로젝트·볼륨의 Mock 및 빈 프로필에서 기동과 진단을 통과했다. Offline Dev의 내부 해시와 현재 소스 일치, wheelhouse 기반 Python 설치, 68개 Backend 테스트, `npm ci --offline`, TypeScript 및 Production Build도 통과했다. npm에서 esbuild 설치 스크립트 허용 목록 경고가 있었으나 빌드에는 영향이 없었다. 이 호스트의 Windows에는 VC++ 런타임 DLL이 설치되어 있었으므로 해당 런타임이 없는 OS는 검증하지 않았다.

## 반입과 실행 전

- 외부의 SHA256SUMS.txt와 ZIP을 대조한다. 예를 들어 PowerShell에서 `Get-FileHash .\*.zip -Algorithm SHA256`을 실행한다. ZIP 안의 FILES.sha256은 압축 해제 직후 파일별 확인용이다. 배포 목록은 DEPENDENCIES.json을 참조한다.
- 브라우저의 자동 저장·동기화, 개발자 도구의 HAR 저장과 외부 공유를 피한다. 이 제품에는 사용자 인증이 없다. 개인 전용 VDI의 localhost에서만 사용한다. 토큰·운영 응답·개인정보는 소스, 시연 DB, 스크린샷에 넣지 않는다.
- VDI에서 재접속·재부팅 뒤 로컬 디스크나 사용자 프로필이 초기화될 수 있다. 담당자와 영구 저장 위치, 용량, 실행 권한, 백업·복구 방법을 확인하기 전에는 시연만 한다. PostgreSQL 데이터 디렉터리는 파일 잠금과 동기 쓰기를 지원하는 승인된 전용 영구 디스크에 둔다. 동기화 폴더와 공유 클러스터 사용은 피한다.

## Windows Portable 및 개발판

1. ZIP 내부에서 직접 실행하지 말고 쓰기가 가능한 짧은 경로에 모두 푼다. 예시는 `C:\QRM`이다. 운영 자료는 개발 소스와 분리한다. Windows PowerShell 5.1과 CMD를 기준으로 한다.
2. 첫 기동 전 `portable.json`에서 web_port, postgres_port, data_root, backup_directory를 확인한다. 기본 웹은 http://127.0.0.1:8000 이며 DB는 127.0.0.1:55432다. 이미 사용 중인 포트가 있다면 다른 번호를 설정한다. JSON의 Windows 경로는 `D:/Approved/QRM` 형태로 적는다. 실행 중에는 설정을 바꾸거나 폴더를 옮기지 않는다.
3. `preflight.bat`을 실행한다. Windows·CPU, 메모리와 저장 공간, 쓰기 권한, 포트, DLL, PostgreSQL 도구와 Python 모듈을 확인한다. Windows에 Microsoft VC++ v14 x64 런타임이 없으면, 특히 MSVCP140.dll이 없으면 PostgreSQL이 시작되지 않을 수 있다. 사내 담당자에게 [Microsoft 공식 런타임](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170) 설치 및 허용을 요청한다. 임의 DLL을 복사하지 않는다.
4. **빈 DB**는 `start.bat`으로 시작한다. **가상 시연**은 `start.bat -Mock`을 사용한다. 같은 포트에서 두 프로필을 동시에 시작할 수 없다. 한 프로필을 먼저 종료한다. `-NoBrowser`를 덧붙이면 브라우저를 자동으로 열지 않는다. 시작 중 포트 충돌이 발생하면 다른 앱을 종료하지 않고 중지한다.
5. 최초 실행에서만 DB 클러스터와 계정 키를 생성한다. 재실행 시 기존 클러스터에 Alembic을 적용한다. Mock 초기 자료는 해당 프로필에서만 최초 적용한다. 실제 업무 시험용 빈 DB에서는 Mock 탐지 저장과 Mock 목록 가져오기를 차단한다. 진단 화면의 Mock 조회는 메모리에서 동작한다.
6. 브라우저에서 `/api/v1/health`, `/docs`, `/integrations`를 확인한다. Swagger는 로컬 파일을 사용한다. `status.bat`, `backup.bat`, `stop.bat`을 사용한다. 시연 DB에서는 각각 `-Mock`을 붙인다. 같은 이름의 ps1 파일도 지원한다. 프로세스가 실행 중이면 창을 닫아도 남을 수 있으므로 명시적으로 종료하고 상태를 확인한다.
7. 비정상 종료 후에는 상태와 로그를 살핀다. 실행 파일 경로, PID, 생성 시각이 맞는 인스턴스만 종료한다. 소유권 확인 실패 시 관리 담당자에게 확인한다. 임의로 postgres.exe를 종료하거나 postmaster.pid, 키 또는 DB 파일을 삭제하지 않는다.

기본 데이터 폴더는 실행 경로의 data다. data_root를 지정하면 아래 하위 폴더가 그곳에 생성된다.

| 하위 경로 | 내용 |
| --- | --- |
| postgres/empty, postgres/mock | 독립된 PostgreSQL 17 클러스터 |
| logs | 백엔드, PostgreSQL과 제어 도구의 로컬 로그 |
| config | 현재 사용자 DPAPI로 보호한 암호, 실행 상태, 선택적 공개 CA 파일 ca.pem |
| exports | 향후 승인된 산출물용 빈 경로 |
| backups | 가상 시연의 기본 백업 경로 |

Windows DB 초기 암호는 무작위 생성한다. initdb 실행 동안 사용자 임시 폴더에 암호 파일을 만들고 직후 정리한다. 최초 계정과 프로필을 유지해야 DPAPI 키를 사용할 수 있다. 사용자 프로필이 초기화되면 DB 파일이 남아도 복호화에 실패할 수 있다. 운영 백업은 승인된 사내 저장소의 기존 절대 경로를 backup_directory에 설정한 뒤 수행한다. 빈 DB 프로필은 외부 경로가 없으면 백업을 거부한다. pg_dump 사용자 정의 형식이며 백업 자체는 암호화되지 않는다. 권한과 저장소 암호화를 확인한다. pg_restore 목록 검사는 복구 훈련을 대신하지 않는다.

## QRadar 수동 시험

- [연동 절차](../docs/QRADAR_INTEGRATION.md)와 [인수인계](../docs/HANDOVER.md)를 읽는다. 개발 문서의 5173 링크는 Windows에서 설정한 웹 포트로 바꾼다. 기본 연결은 Mock, SSL 검증 켜짐, 자동 수집 꺼짐이다. Offense 수집은 미리보기와 별도 승인을 거치며 실제 메일 발송은 없다.
- API 연동 설정 → VDI 사전 점검 → 로컬 환경 점검은 QRadar 접속 없이 실행한다. Docker에서는 백엔드 컨테이너의 결과다. Windows 호스트는 별도로 확인한다.
- 승인된 콘솔 호스트를 수동 입력하고 **TCP 및 인증서 점검**을 누르거나 `preflight.bat -QRadar console.example.invalid`의 예시를 교체하여 실행한다. 이때만 토큰 없이 TCP 443과 TLS 인증서 체인을 확인한다. 네트워크 점검은 SSL 검증을 항상 수행한다. API 요청은 설정한 HTTPS 원점에 직접 연결한다. 환경 프록시 값을 전송하지 않는다. 프록시 필수망이면 관리자에게 연결 방식 검토를 요청한다.
- 사설 CA는 설정 화면에서 공개 PEM만 입력해 적용하거나 Windows 데이터 경로의 config/ca.pem에 두고 재시작한다. 개인 키는 넣지 않는다. API 인증과 버전 조회는 별도의 수동 시험이다. 시험 후 임시 토큰 및 CA를 지우고 Mock으로 복귀한다. 일반 계정에서 보안 정책을 우회하지 않는다.

## Docker 오프라인판

승인된 Linux amd64 Docker 엔진과 Compose v2가 설치되어 실행 중인 경우에만 사용한다. VDI의 가상화, WSL2, Hyper-V와 Docker Desktop 실행 권한은 현장에서 확인한다. 개발용 Compose와 분리한 qrm_vdi_empty, qrm_vdi_mock 프로젝트와 전용 볼륨을 사용한다.

1. Docker ZIP을 별도 경로에 풀고 `load.bat`으로 images.tar를 한 번 로드한다. 이 패키지 전용 태그가 기존에 있으면 먼저 충돌을 확인한다.
2. `start.bat` 또는 `start.bat -Mock`으로 시작한다. 포트 변경은 PowerShell에서 시작 전에 `$env:QRM_WEB_PORT='18000'`, `$env:QRM_FRONT_PORT='15173'`처럼 지정한다. 기본 웹 5173, 백엔드 8000은 모두 127.0.0.1로 제한한다. DB는 Compose 내부에서만 접속한다.
3. `status.bat`으로 확인하고 `stop.bat`으로 종료한다. 시연 DB는 동일하게 -Mock을 붙인다. pull_policy는 never이며 up --no-build --pull never로만 실행한다. 중지 후 볼륨과 data/config의 프로필별 무작위 DB 암호 파일을 함께 유지한다. Docker 암호 파일은 로컬 평문이므로 개인 전용 암호화 경로에서 접근을 제한한다. 삭제 시 기존 DB 접속이 불가능할 수 있다. 운영 DB 백업 절차는 사내 DBA와 정한다.

## 오프라인 개발판

- 전체 개발 소스와 Portable 구성을 함께 제공한다. 실행판과 다른 경로에 풀고 별도 포트와 전용 Mock 데이터 경로를 사용한다. 실행판의 DB 디렉터리를 함께 열지 않는다. 코드 변경 전 `stop.bat -Mock`으로 개발판을 종료한다.
- 기본 Python 의존성은 이미 준비되어 있다. 재구성하려면 `install-python.bat`으로 내장 Python에서 pip --no-index --find-links wheelhouse를 실행한다. requirements.lock은 Windows x64 CPython 3.14용이다. 추가 패키지는 별도 심사와 반입이 필요하다.
- frontend/src 수정 후 `rebuild.bat`을 실행한다. 동봉한 Node.js와 npm-cache로 npm ci --offline, TypeScript 검사 및 Vite 빌드를 수행하고 www에 반영한다. 이 명령은 개발판의 frontend/node_modules를 재구성한다. 개발판 전용 폴더에서만 실행한다.
- backend/app 수정 후 `restart-backend.bat -Mock`으로 다시 실행한다. 이 스크립트는 해당 프로필의 전용 DB와 서버를 함께 재시작한다. 변경을 반영하고 새로고침한다. 백엔드 테스트는 `python\python.exe -B -m pytest -q`로 실행한다. 브라우저 자동화에는 별도 승인된 Chrome 등이 필요하다.
- 실제 운영 응답과 개인 식별값은 로컬 소스에 넣지 않는다. 확인한 필드명만 사용해 합성 시험 데이터를 만든다. 공식 API 경로와 메서드는 [오프라인 참조표](API_REFERENCE.md)를 보고 사내 콘솔의 지원 버전 문서와 대조한다.

## 장애가 발생한 경우

`diagnose.bat`으로 독립 점검하고 `collect_logs.bat`으로 마스킹된 분석 ZIP을 생성한다. 가상 시연은 두 명령 모두 `-Mock`을 붙인다. 기본 로그 위치는 data/logs, ZIP 위치는 data/exports다. 웹의 시스템 관리 → 시스템 진단 및 로그에서 마스킹된 최근 로그를 확인한다. [장애 대응 안내](../docs/TROUBLESHOOTING.md)에 오류별 대응 절차가 있다.
