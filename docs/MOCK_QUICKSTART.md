# 가상 데이터로 시작하기

HF9의 연동·보안 관리에서 Mock Offense로 AQL 직접 시험과 목록 동기화를 확인할 수 있습니다. 동일 콘솔을 요구하는 근거 비교·자료 갱신은 합성 HTTP 테스트에서 확인합니다. Mock 오류가 나면 원인을 확인하고 해당 환경을 유지하세요.

실제 QRadar, 인사 DB와 SMTP 정보가 필요하지 않습니다. 사내 환경과 분리한 새 DB를 사용하세요.

## Windows Portable

[README의 실행 순서](../README.md)를 따릅니다. 압축을 푼 폴더에서 `.\preflight.bat -Mock`과 `.\start.bat -Mock`을 실행합니다. 최초 관리자는 `data\setup-mock.key`로 생성합니다.

## 소스에서 실행하기

Windows PowerShell 기준입니다. Python 3.14, Node.js 24, PostgreSQL 17을 준비합니다. PostgreSQL에 Mock 전용 빈 DB와 해당 DB를 소유하는 개발 계정을 먼저 준비합니다.

### 1. 로컬 환경 설정

저장소 루트에서 실행합니다. 기존 `.env`가 있다면 덮어쓰지 말고 가상 데이터 전용 설정인지 먼저 확인하세요.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`에 개발 DB 이름, 사용자, 임의의 비밀번호와 로컬 포트를 설정합니다. 기본 포트는 `55432`입니다. `QRADAR_MODE=mock`과 `QRM_HR_JDBC_ENABLED=0`을 유지하고 연동 주소와 토큰은 비워 둡니다. 같은 이름의 PowerShell 환경 변수가 파일보다 우선합니다.

### 2. 백엔드 시작

```powershell
Set-Location backend
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:QRM_PROFILE = 'mock'
$env:QRADAR_MODE = 'mock'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. 프런트엔드 시작

두 번째 PowerShell을 저장소 루트에서 엽니다.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

[로그인 화면](http://127.0.0.1:5173/login)을 Chrome에서 열고 최초 관리자 생성 화면에서 `backend\data\setup-mock.key`의 일회용 값을 사용합니다. 위 명령에서 `QRM_PROFILE`을 지정하지 않은 기존 개발 환경의 키는 `setup-local.key`입니다. `QRM_DATA`를 별도로 지정했다면 그 경로를 확인하세요.

## 첫 검토

1. **탐지 관리 → Offense 조회 및 수집**에서 Mock 데이터를 수집합니다.
2. **소명 관리 → 소명 통합 목록 → 검토 대기**에서 대상자별로 나뉜 건을 선택합니다.
3. 메일 작성으로 이동해 대상자 정보와 요약을 확인하고 Excel을 내려받아 다른 사용자의 자료가 없는지 대조합니다.
4. 발송 전 종료합니다. 소스에서 실행했다면 두 터미널에서 각각 Ctrl+C를 누릅니다.

자동 시험의 인증 생략 서버는 개발 로그인 확인용으로 사용할 수 없습니다. SMTP 시험은 별도 로컬 Mailpit에서만 수행합니다. [검증과 버전 관리](../CONTRIBUTING.md)를 참고하세요.
