# 공개용 Mock 실행

공개 권리 확인 후 합성 자료만 사용하는 절차다. 준비된 Windows ZIP을 별도 폴더에 풀고 start.bat -Mock을 실행한다. data/setup-mock.key는 로컬 담당자만 읽도록 한다. 최초 관리자 암호를 새로 정한다. 실제 연결과 예약은 활성화하지 않는다.

소스 실행은 Python 3.14, Node.js 24, 독립 PostgreSQL 17을 사용한다. .env.example을 로컬 .env로 복사하고 별도 개발 DB와 임의 암호를 설정한다. backend에서 가상환경에 requirements-dev.txt를 설치하고 python -m alembic upgrade head, python -m app.seed, python -m uvicorn app.main:app 순서로 실행한다. frontend에서 npm ci, npm run dev를 실행한다. 개발 서버의 초기 키는 backend/data/setup-local.key이다.

탐지 관리 → Offense 조회 및 수집 → Mock 수집 → 소명 관리 → 소명 통합 목록 → 검토 대기 → 요청 결정 → 미리보기 순서로 진행한다. 자료를 비교한 후 발송 전 종료한다. 인터넷 없이 실행하려면 의존성이 포함된 검증 배포본을 사용한다.
