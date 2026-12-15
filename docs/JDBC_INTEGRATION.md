# JDBC · v1.0.0-rc.2-hotfix.9

기존 HR_JDBC.md의 승인 목록과 필드 매핑을 사용한다. 임의 JAR 업로드는 허용하지 않는다. 읽기 전용 DB 계정·허용 호스트·검증 가능한 TLS를 준비한다. Worker는 UTF-8로 결과를 반환한다. 접속 암호는 메모리에만 보관한다.

Windows는 관리자가 검증한 JDK와 드라이버를 별도로 준비한다. portable.json에 QRM_JAVA_HOME, QRM_JDBC_DRIVER_DIR, QRM_HR_JDBC_ENABLED, QRM_HR_ALLOWED_HOSTS를 명시한다. Linux 이미지에는 Temurin JDK와 PostgreSQL Driver가 있다. 초기 연결과 동기화는 꺼져 있다.

기존 직급 값은 DB에 보존하되 신규 매핑과 기본 출력에서 제외한다. 인사정보 연동에서 사용자 ID·이름·이메일과 선택 부서을 매핑한다. 미리보기와 대기 자료를 검토한 뒤 반영한다. 빈 결과·오류·중복 사번은 반영을 중단한다. 수동 등록값은 우선 보존한다. 운영 관리에서 JDBC 분 단위를 0으로 설정하면 예약하지 않는다. 변경된 원천 명단과 수동 등록 충돌을 검토한 뒤 활성화한다.

로컬 PostgreSQL 17과 42.7.15 드라이버로 합성 데이터만 조회했다. 실제 사내 TLS, Oracle, SQL Server, MySQL, MariaDB와 기타 Driver는 검증하지 않았다.
