# 변경과 버전 관리

[작업 지침](AGENTS.md)을 먼저 읽고 [요구사항](docs/REQUIREMENTS.md)에서 변경 범위를 확인합니다. 공개할 권리와 라이선스가 결정되기 전에는 외부 기여를 병합하지 않습니다.

## 변경 한 건을 남기는 방법

1. `git status --short --branch`로 현재 브랜치와 기존 변경을 확인합니다. 이번 수정과 기존 미커밋 변경을 구분합니다.
2. 재현 조건, 원인, 변경한 동작, 검증한 결과를 기록합니다. [변경 이력](CHANGELOG.md)의 **미배포**에 사용자가 알아야 할 차이를 추가합니다.
3. 변경 기능의 성공·실패 사례를 확인합니다. 메일 관련 변경은 대상자 격리, 승인 무효화, 중복 발송 차단까지 확인합니다.
4. 관련 파일과 변경 부분만 선택하고 `git diff --cached --stat`과 `git diff --cached --check`로 확인합니다. 전체 폴더를 한 번에 추가하지 않습니다.
5. 승인받은 변경 단위마다 로컬 커밋 하나를 만듭니다. 완료 보고에 브랜치, 짧은 커밋 해시, 검증 결과를 남깁니다. 원격 저장소와 공개 범위를 확인하고 Push는 별도 승인을 받습니다.

| 변경 유형 | 커밋 제목 예시 |
| --- | --- |
| 동작 수정 | `fix(smtp) 승인 후 주소 변경 시 재승인 요청` |
| 화면 개선 | `fix(reviews) 목록으로 돌아갈 때 검색 조건 유지` |
| 문서 수정 | `docs(readme) Mock 실행 절차 정리` |
| 테스트 추가 | `test(mail) 다른 대상자 첨부 차단 검증` |

## 배포 후보를 만들 때

개별 수정은 Git 커밋 해시로 구분합니다. 검증용 패키지를 새로 만들 때 **한 번만** 후보 번호를 올립니다. 예를 들어 `v1.0.0-rc.1` 다음 검증본은 `v1.0.0-rc.2`입니다. 현장 누적 수정판은 `-rc.N-hotfix.M`으로 구분합니다. 이 버전에서 `--next-rc`를 실행하면 hotfix 접미사를 제거하고 다음 RC로 이동합니다. 문서 수정이나 Push 횟수에 따라 배포 번호를 올리지 않습니다.

- `frontend/package.json`의 숫자 버전을 화면과 두 패키징 스크립트가 사용합니다. API와 진단 ZIP은 `backend/app/__init__.py`의 버전을 사용합니다.
- 저장소 루트에서 `python deploy/check_version.py`로 버전을 대조합니다. 새 검증본 준비 시에만 `python deploy/check_version.py --next-rc`를 실행합니다. 이 명령은 앱, 잠금 파일, Linux 이미지 참조를 갱신하며 Git 명령을 실행하지 않습니다.
- 변경 이력의 미배포 내용을 새 버전과 날짜 아래로 옮깁니다. README, RELEASE_NOTES, 로드맵, 인수인계, 배포·검증 문서는 **실제로 확인한 범위**와 맞춥니다.
- 기존 패키지는 보존합니다. 새 출력 폴더에 빌드하고 새로 설치한 뒤 재시작과 데이터 보존을 확인합니다. 원본 커밋, 수정 여부, 소스 목록 해시, 파일 크기, SHA-256, 시험 환경과 미검증 항목을 배포 기록에 남깁니다.
- 정식 전환은 별도 결정입니다. 정식 배포 이후에는 호환성 유지 수정에 패치 번호, 호환 기능 추가에 마이너 번호, 호환성이 깨지는 변경에 메이저 번호를 사용합니다.

## 검증 명령

[Mock 개발 환경](docs/MOCK_QUICKSTART.md)을 준비한 뒤 저장소 루트에서 실행합니다. 테스트용 포트를 비워 두고 별도 DB를 사용합니다. 로컬 Mailpit과 JDK를 준비하지 못했다면 건너뛴 시험을 기록합니다.

```powershell
.\backend\.venv\Scripts\python.exe deploy/check_version.py
.\backend\.venv\Scripts\python.exe -m pytest -q -rs
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:workflow
.\backend\.venv\Scripts\python.exe deploy/check_public.py
.\backend\.venv\Scripts\python.exe deploy/check_public.py --branches-tags
```

첫 번째 공개 검사는 로컬 도구의 체크포인트까지 포함합니다. 두 번째 검사는 브랜치·태그·원격 추적 참조와 HEAD를 비교합니다. 두 검사 모두 현재 파일을 포함합니다. 각 경고는 [공개 검토 절차](docs/PUBLIC_REVIEW.md)에 따라 확인합니다.

[CI](.github/workflows/ci.yml)는 읽기 권한으로 검사를 실행합니다. 운영 비밀과 사내 연결을 사용하지 않습니다. 로컬 커밋, Push, 공개 전환, Tag, Release는 각각 승인 범위를 확인합니다.
