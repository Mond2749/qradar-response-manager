# QRadar Response Manager

QRadar Response Manager는 보안 담당자가 IBM QRadar에서 탐지한 내부정보 유출 의심 건을 검토하고 **소명 요청부터 회신 처리까지** 관리하는 웹 애플리케이션입니다.

**v1.0.0-rc.2-hotfix.9 · Windows 사내 검증 후보**　[HF별 검증 기록](docs/HF9_VALIDATION.md)　[변경 이력](CHANGELOG.md) · [Mock 실행](docs/MOCK_QUICKSTART.md) · [배포 안내](docs/DEPLOYMENT.md) · [보안](SECURITY.md)

> 이 저장소에는 소스 코드와 가상 데이터 예시가 포함되어 있습니다. 사내 검증용 Windows·Linux 패키지와 운영 데이터는 제외했습니다. 정식 v1.0.0 배포 여부는 사내 검증 후 결정합니다.

## 대상자별 소명 관리

같은 QRadar Offense에 여러 사용자가 포함되어도 소명 건은 대상자별로 관리합니다. 담당자는 **소명 통합 목록**에서 각 사용자의 관련 로그와 명단 정보를 확인하고 소명 요청 여부를 결정합니다.

소명 요청 메일의 요약표와 Excel 첨부파일에는 해당 대상자의 로그만 사용합니다. 담당자는 수신자와 첨부 내용을 확인하고 승인한 뒤 메일을 발송합니다.

![가상 데이터로 본 소명 통합 목록의 대상자별 검토 상태와 명단 매핑 결과](docs/mock-review.png)

## 업무 흐름

| 단계 | 담당자가 하는 일 | 메뉴 |
| --- | --- | --- |
| 1. 수집 | 조회 범위와 탐지를 확인합니다. 시스템·정책 매핑과 AQL 조회 결과를 확인합니다. | 탐지 관리 → Offense 조회 및 수집 |
| 2. 검토 | 대상자별 상세 내역을 보고 **메일 작성**, **사유를 남기고 제외**, **발송 없이 완료** 중 하나를 선택합니다. | 소명 관리 → 소명 통합 목록 |
| 3. 작성 | 정책 양식으로 만든 요약과 Excel을 검토하고 To·CC를 직접 입력합니다. | 메일 작성 탭 |
| 4. 승인·발송 | 최종본을 승인하고 별도로 발송합니다. 승인 내용이 바뀌면 다시 승인합니다. | 발송 대기 탭 |
| 5. 회신·완료 | Outlook에서 회신을 확인한 뒤 소명 내용과 검토 의견을 기록합니다. | 소명 진행 → 회신 완료 → 소명 완료 |

- 동일한 사용자라도 시스템이나 정책이 다르면 별도 건으로 관리합니다. 조건이 같은 검토 대기 건은 담당자가 선택해 묶습니다.
- 같은 Offense의 추가 이벤트는 자동 반영되지 않습니다. 관리자는 **환경 설정 → 연동·보안 관리**에서 근거와 전체 조회를 비교하고, 승인 이력이 없는 단일 초안만 미리보기 후 갱신할 수 있습니다.
- 기본 요약은 KST 탐지일·정책·건수입니다. 상세 Excel은 설정이 없으면 발생일시 한 열만, devicetime이 없으면 탐지정책만 표시합니다. **탐지 정책 관리 → 정책별 Excel 열** 또는 저장한 초안에서 필요한 열을 지정하세요.
- 주소 미매핑이나 이메일 누락은 관리자만 허용 도메인과 본인 주소를 확인하고 근거 5~300자로 개별 승인할 수 있습니다. 명단 충돌과 중복 주소는 차단됩니다.
- SMTP 결과가 불명확하면 **전송 확인 필요**에서 결과를 확인합니다. 자동 재발송은 하지 않습니다.

## 빠른 시작

Mock 모드에서는 가상 데이터로 소명 업무를 시험할 수 있습니다. 기본 설정에서는 예약 수집과 메일 발송이 꺼져 있습니다.

### 소스로 실행하기

Python 3.14, Node.js 24와 별도 PostgreSQL 17을 준비합니다. [Mock 실행 안내](docs/MOCK_QUICKSTART.md)에 따라 환경 설정, DB 마이그레이션, 가상 데이터 등록 후 백엔드와 프런트엔드를 시작합니다. 기본 접속 주소는 [로컬 개발 로그인](http://127.0.0.1:5173/login)입니다.

### Windows Portable을 이미 가지고 있다면

검증용 ZIP을 **새 폴더**에 풀고 해당 폴더에서 PowerShell을 엽니다. 기본 포트는 웹 `8000`, PostgreSQL `55432`입니다.

```powershell
.\preflight.bat -Mock
.\start.bat -Mock
```

1. Chrome에서 [로그인 화면](http://127.0.0.1:8000/login)을 엽니다.
2. 최초 실행 시 `data\setup-mock.key`의 일회용 키로 관리자를 생성합니다. `admin`, `root`, `qradar`는 관리자 ID로 사용할 수 없습니다.
3. **탐지 관리 → Offense 조회 및 수집**에서 가상 탐지를 수집하고 **소명 통합 목록 → 검토 대기**를 엽니다.
4. 테스트가 끝나면 `.\stop.bat -Mock`으로 종료합니다. 다시 실행할 때는 같은 폴더와 프로필을 사용합니다.

| 다른 환경에서 시작하기 | 준비 사항 |
| --- | --- |
| [Linux 오프라인 설치](docs/DEPLOYMENT.md) | linux/amd64, Docker Engine, Compose, TLS 인증서 |
| [사내 검증 절차](docs/COMPANY_VALIDATION_GUIDE.md) | 가상 데이터와 분리된 DB, 승인된 연결 범위 |

## 시스템 구성

```text
Chrome  →  React · TypeScript  →  FastAPI  →  PostgreSQL 17
                                      ├─ QRadar REST API · Ariel AQL
                                      ├─ SMTP 서버
                                      └─ JDBC 인사정보 조회 (선택)
```

- **데이터**　Raw AQL은 개인별 Excel 상세 내역에, Summary AQL은 메일의 요약 표에 사용합니다. 여러 탐지의 집계값을 임의로 합산하지 않습니다.
- **보안**　서버가 역할과 세션, 대상자와 첨부의 연결, 승인본 일치 여부를 확인합니다. 발송 당시 본문·첨부·결과를 보존합니다.
- **운영**　수집 실패는 **운영 관리 → 작업 실행 이력**에서, API 요청과 오류는 **시스템 진단 및 로그**에서 확인합니다.

## 검증 범위

| 로컬에서 확인한 항목 | 사내에서 확인할 항목 |
| --- | --- |
| 가상 탐지 수집, 대상자 분리, 메일 미리보기와 XLSX 내용 | 실제 QRadar API 응답, 정책별 AQL과 대상자 매핑 |
| 모의 SMTP 수락, 승인본 대조, 중복 발송 차단 | 사내 SMTP 인증·TLS·릴레이 정책과 실제 인사 DB |
| Windows Portable Mock 검증과 격리 DB 회귀 시험 | 사내 VDI 제약, Rocky Linux 호스트와 사내 인증서 |

HF9의 실제 실행 결과와 미검증 범위는 [검증 기록](docs/HF9_VALIDATION.md)에 정리했습니다. 이전 승인본은 취소하고 새 미리보기에서 다시 승인하세요. 이미 수락된 메일은 재발송하지 마세요.

[기능 감사](docs/FUNCTIONAL_AUDIT.md) · [검증 기록과 남은 과제](docs/HANDOVER.md) · [문제 해결](docs/TROUBLESHOOTING.md)

## 더 알아보기

| 주제 | 문서 |
| --- | --- |
| 설계 | [요구사항](docs/REQUIREMENTS.md) · [아키텍처](docs/ARCHITECTURE.md) · [DB 설계](docs/DATABASE_DESIGN.md) |
| 연동 | [QRadar](docs/QRADAR_INTEGRATION.md) · [SMTP](docs/SMTP_INTEGRATION.md) · [JDBC](docs/JDBC_INTEGRATION.md) |
| 개발 | [로드맵](docs/ROADMAP.md) · [기여와 버전 관리](CONTRIBUTING.md) · [작업 지침](AGENTS.md) |
| 공개 검토 | [공개 범위](docs/PUBLIC_REVIEW.md) · [서드파티 라이선스](THIRD_PARTY.md) · [배포 노트](RELEASE_NOTES.md) |
