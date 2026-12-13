# 인사정보 JDBC 연동 개발 안내

## 현재 구현 범위

현재 STEP 6 개발 상태는 다음과 같다.

- JDBC 작업은 Python Backend 안에 JVM을 임베드하지 않고 별도 Java Worker 프로세스로 실행한다.
- 개발 실행은 JDK로 Worker를 컴파일하며, 배포 실행은 사전 컴파일한 Worker 클래스와 동봉 Java Runtime 경로를 사용할 수 있다.
- JDBC Driver는 관리자가 지정 폴더에 배치하고 `approved-drivers.json`에 파일명, Driver Class, 버전과 SHA-256을 등록한다. 웹 화면에서 JAR 업로드나 다운로드를 하지 않는다.
- 웹 화면은 연결 설정과 승인 Driver 목록을 보여준다. 연결·SQL 시험은 기본 비활성화다.
- 비밀번호는 백엔드 프로세스 메모리에만 보관하고 API 응답과 진단 로그에 반환하지 않는다.
- 설정·연결·조회 시험 응답은 `Cache-Control: no-store`를 사용하며, 화면에서 메모리에 저장한 비밀번호를 지울 수 있다.
- 승인 Driver registry에 잘못된 형식의 항목이 있으면 이를 조용히 건너뛰지 않고 registry 오류로 처리한다.
- 단일 SELECT, 조회 건수 제한, Worker 시간 제한, 드라이버 경로 및 SHA-256을 검사한다. 실제 인사 DB 연결, 동기화, 필드 매핑, 인사정보 저장은 아직 구현하지 않았다.

운영 적합성은 확정되지 않았다. 현재 애플리케이션에는 사용자 로그인이나 역할 기반 권한이 없으므로 이 설정 화면은 로컬 개발용이다. 회사 사용자 정보가 표시될 수 있는 SQL 시험이나 실제 연결을 하지 않는다.

## 승인 Driver 등록

`QRM_DATA`가 설정되면 기본 Driver 폴더는 `QRM_DATA\jdbc-drivers`이며, 설정되지 않으면 백엔드 실행 폴더 아래 `jdbc-drivers`를 사용한다. `QRM_JDBC_DRIVER_DIR`로 별도 지정할 수 있다. 관리자가 라이선스와 공급처를 확인한 JDBC JAR만 이 폴더에 직접 배치한다. 프로젝트에서 Driver를 내려받거나 브라우저 업로드를 실행하지 않는다.

합성 예시:

```json
[
  {
    "id": "sample-postgres",
    "name": "Synthetic PostgreSQL Driver",
    "database_type": "PostgreSQL",
    "driver_class": "org.example.jdbc.Driver",
    "version": "0.0-example",
    "jar": "sample-postgres.jar",
    "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
  }
]
```

예시 값은 사용할 수 있는 Driver를 나타내지 않는다. 등록된 실제 파일의 SHA-256과 다르면 Worker에서 실행할 수 없다. JDBC Driver JAR은 실행 가능한 코드이므로 확인되지 않은 파일을 등록하지 않는다. 라이선스상 재배포가 금지된 JAR은 오프라인 패키지에 포함하지 않는다.

## 연결 시험 제한

- `.env.example`의 기본값은 `QRM_HR_JDBC_ENABLED=0`이다. 승인된 격리 개발 환경에서만 관리자가 `1`로 설정한다.
- 연결 대상 호스트는 `QRM_HR_ALLOWED_HOSTS`의 쉼표 구분 목록과 정확히 일치해야 한다. 이 목록에는 승인된 내부 DB 호스트만 입력한다.
- 알려진 DB 종류는 JDBC URL에 TLS 인증서·호스트명 검증 옵션을 요구한다. 이는 URL 옵션의 존재만 확인하며 Driver가 실제로 검증하는지는 보장하지 않는다. 회사 DB 시험 전 승인된 Driver 버전과 TrustStore를 별도로 검증해야 한다. `Other`는 검증 프로필이 없어 연결 시험이 거부된다.
- 조회 계정은 DB에서 읽기 전용이어야 하며 승인된 View에만 접근해야 한다. 애플리케이션의 SELECT 검사는 DB 권한을 대체하지 않는다.
- 설정은 현재 백엔드 프로세스 메모리에만 유지되고 재시작 시 초기화된다. API 요청은 로컬 접속만 허용하며, 이는 관리자 인증을 대신하지 않는다.
- 웹 브라우저에는 설정 응답의 캐시를 금지한다. 비밀번호를 비우고 저장하면 기존 메모리 값을 유지하며, 별도 비밀번호 지우기를 선택해 저장하면 백엔드 메모리 값이 제거된다.
- 테스트는 합성 JDBC Driver로만 수행한다. 실제 인사 DB, 회사 네트워크, 실제 인사정보는 사용하지 않는다.

현 구현은 화면 설정과 연결/SQL 시험까지만 다룬다. HR 필드 매핑, staging 및 원자적 동기화, 비활성 후보와 동기화 이력, 소명 대상자 재검증은 후속 구현 범위다.

다음 단계 전반은 [로드맵](./ROADMAP.md)과 [인수인계](./HANDOVER.md), 프로젝트 운영 범위는 [README](../README.md)를 참고한다.
