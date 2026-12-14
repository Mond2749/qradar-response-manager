# QRadar Response Manager · STEP 6 사내 검증판

2026-12-14 Windows Portable은 합성 자료 검증용이다. STEP 4·5 및 인수한 Ariel 승인 흐름, Offense 전체 원본 저장, 시스템별 Description 분류·재분류와 제한된 Mock Raw/Summary AQL을 포함한다. DB는 d630fb5182aa까지 적용한다. 관리자는 로컬 담당자로 표시되며 로그인과 역할 검증이 없다. 메일은 미리보기만 가능하다. 기존 데이터 디렉터리를 재사용하지 않는다.

아래 0.1.0 기록은 이전 배포판에만 적용한다.

# QRadar Response Manager v0.1.0

2026-12-13 기준 Mock 중심의 로컬 개발·폐쇄망 검증판이다. 실제 업무 데이터와 운영 인증정보는 포함하지 않는다.

## 포함된 기능과 배포판

- Mock 탐지 관리, 정책 분류 및 대상자별 데이터 분리
- 소명 상태의 개별·일괄 변경, 변경 이력과 집계
- Windows x64 Portable, Docker Offline, Offline Dev 패키징
- Windows/Docker 진단, 로컬 로그, 마스킹된 진단 ZIP 생성

세 ZIP의 정확한 파일명, 크기, SHA-256은 배포 폴더의 `SHA256SUMS.txt`와 `DEPENDENCIES.json`을 확인한다. ZIP 내부 파일 무결성은 `FILES.sha256`으로 확인한다.

## 검증

- Backend Pytest: 68 passed
- 브라우저 테스트: 기본 4 passed, 소명/진단 업무 흐름 8 passed
- Frontend TypeScript 검사와 Production Build: passed
- 별도 PostgreSQL 테스트 DB에서 Backend 재시작 후 소명 상태와 이력 유지: passed
- Windows Portable: 시스템 Python, Node.js/npm, PostgreSQL 도구, Docker를 PATH에서 제외하고 동봉 런타임으로 Mock/빈 프로필 기동, 진단, 로그 수집, 종료를 확인했다.
- Docker Offline: 기존 개발 프로젝트와 분리된 테스트 프로젝트에서 이미지 오프라인 로드, Mock/빈 프로필, Health, 진단, 로그 ZIP, 종료를 확인했다.
- Offline Dev: ZIP 내부 파일 해시 6,684개와 현재 소스 66개 파일의 일치를 확인했다. 별도 디렉터리에서 wheelhouse 기반 Python 설치, `pip check`, Pytest 68개, `npm ci --offline`, TypeScript 및 Production Build를 통과했다. npm은 esbuild 설치 스크립트 허용 목록 경고를 표시했지만 빌드에 성공했다.

## 미완료 및 제한

- 실제 QRadar Offense 수집 파이프라인은 구현되지 않았다. Real 모드는 수동 연결 진단용이며 이번 검증에서 운영 QRadar에 접속하지 않았다.
- 메일 템플릿, 대상자별 Excel 생성, 검토·승인, 실제 메일 발송은 구현되지 않았다.
- 사용자 인증, 사내 VDI 정책, 재부팅 후 데이터 보존, 운영 백업 복원은 검증 대상이 아니었다.
- Windows 실행 환경의 VC++ 런타임이 필요할 수 있다. 런타임 DLL이 없는 Windows 환경은 검증하지 않았다.
