# 기여 절차

공개 권한이 확인된 합성 자료만 사용한다. 변경 전 AGENTS.md와 관련 요구사항을 확인한다. 테스트는 격리된 Mock과 로컬 Mailpit을 사용한다. 변경 기능의 성공·실패와 대상자 격리를 검증한다. python -m pytest, npm --prefix frontend ci, npm --prefix frontend run build 및 python deploy/check_public.py 결과를 기록한다.

실제 화면, DB, 사내 코드나 인증정보를 올리지 않는다. 공개 라이선스는 미확정이며 권리 확인 전 외부 기여 자료를 병합하지 않는다.
