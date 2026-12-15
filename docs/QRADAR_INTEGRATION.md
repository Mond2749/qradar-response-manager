# QRadar 연동 시험 안내

## v1.0.0-rc.2-hotfix.9

QRadar 7.5.0 UP14, API 27.0이 검증 대상이다. 실제 콘솔은 미검증이다. Real GUI 주소는 QRM_QRADAR_HOSTS의 허용 호스트와 TLS 검증이 필요하다. 연결 실패 시 Mock 전환은 없다.

Offense 조회는 start_time을 사용한다. 동일 ID는 예약 수집에서 제외하므로 뒤에 추가된 이벤트와 상태 변경을 자동 반영하지 않는다. 원격 Offense 상태를 변경하지 않는다. 실제 Raw 수집은 devicetime 밀리초 누락·기간 이탈을 오류로 처리한다. 서버 측 START/STOP 의미와 필드 타입은 현장 확인 대상이다.

지원하는 SELECT 하위 문법만 허용한다. aggregation의 raw_schema·summary_schema는 key, label, format(text, number, kst), required를 가진 배열이다. Summary에는 식별자와 GROUP BY가 필요하다. 별도 Summary AQL의 결과는 Offense별로 구분한다. 기본 요약은 동일 일자·정책별 Raw 행 수를 사용한다. 공유 로그소스의 정책 범위가 모호하면 요약을 보류한다.

## 조회 범위와 사용자 대조

Offense 목록을 수집할 기간과 상세 자료의 업무일은 독립적이다. 로그소스 ID로 시스템을, 설명 키워드·룰로 정책을 판단한다. 미확인 소스는 자동으로 버리지 않는다. 무관한 소스임을 확인한 뒤 탐지 예외 관리에서 ID와 사유를 등록한다. 전체 동기화는 페이지 범위와 총수를 확인한 목록의 신규 ID만 추가한다. 이름 차이와 미반환은 검토 대상으로 남긴다. 예약은 기본 꺼짐이며 같은 콘솔과 유효한 설정이 필요하다.

탐지 정책 관리에서 추출 방식은 Offense 필드, 식별 필드는 offense_source로 설정한다. 이 값이 조회 대상이다. 사용자 ID 필드와 이름 필드는 실제로 반환되는 Raw 열 이름이다. 부서 반환 필드는 별도로 연결한다. 값이 하나면 자동 반영하고 충돌하면 직접 확인한다.

다음은 혼합 소스용 합성 예시다. 실제 매핑과 행위 조건은 관리자가 검증해야 한다.

```sql
SELECT logsourceid, starttime, devicetime, "EMP_NO", "NAME", "ACTION"
FROM events
WHERE logsourceid IN ({{logsource_ids}})
AND "EMP_NO" = '{{user_id}}'
AND "ACTION" = 'download'
ORDER BY devicetime DESC
```

사용자·정책 전체 조회에서는 별도 Summary AQL을 비운다. Raw에 GROUP BY나 INOFFENSE를 직접 추가하지 않는다. 앱이 동일 기간의 근거 조회에 INOFFENSE를 붙인다. 근거가 없거나 전체에 근거가 하나라도 빠지면 중단한다. 선택 소스 전부가 업무 전용임을 확인한 경우에만 행위 필터를 생략한다. 일부만 전용이면 정책을 나눈다.

## KST 업무일과 자료 갱신

- 당일은 정규화한 Offense start_time의 KST 날짜를 사용한다. 지연 0분이면 연결 상한이 최소 1,440분이어야 한다. 기본 연결 상한 60분은 수동으로 늘린다. 기존 정책은 일괄 변경하지 않는다.
- 전날 23시 발생, 다음 날 02시 수신, 다음 날 기준 Offense인 경우에만 전일 배치와 지연 360분을 예시로 시험한다. 연결 상한은 최소 1,800분이다. 수신은 전날 00시부터 다음 날 06시 미만, devicetime은 전날 00시부터 다음 날 00시 미만이다. 지연은 0~1,440분이며 연결 상한은 최대 2,880분이다.
- 연동·보안 관리에서 먼저 근거·전체 비교를 미리 보고 승인한다. 같은 Real 연결로 저장한 Offense만 가능하다. Mock 검증은 합성 HTTP를 사용한다. 독립 AQL 시험은 별도 진단이며 실행 결과를 업무 자료로 저장하지 않는다.
- 갱신은 기존 초안을 저장한 뒤 별도로 미리 보고 승인한다. 승인·발송 이력이나 묶음이 없는 한 대상·한 정책만 허용한다. 성공 시 기존 상세를 교체하고 전후 건수와 해시를 남긴다. 실패하면 원본을 보존한다. 직접 쓴 본문 숫자와 최신 양식은 자동으로 갱신되지 않는다.

## 이전 단계 기록

**현재 확인 범위**는 Mock, 합성 HTTP 응답, 로컬 격리 테스트다. 운영 콘솔의 통신, 권한, 지원 버전과 필드 호환성은 승인된 현장 시험이 필요하다. 상단 API 상태는 로컬 FastAPI의 상태이며 QRadar 연결 여부를 나타내지 않는다. STEP 4에서 탐지 현황의 명시적 승인 기반 수동 수집 경로를 구현했다. 탐지 수집의 기존 Mock 경로와 소명 처리는 계속 가상 데이터를 사용한다.

**이 저장소의 현재 검증에서는 실제 QRadar에 접속하지 않았다.** Real 수집 경로는 모의 HTTP 응답으로만 검증되었으며 운영 환경의 호환성은 미확인이다. STEP 5에서 메일·요약·Excel 템플릿, 대상자별 미리보기와 XLSX 다운로드를 구현했지만 승인과 실제 발송은 구현하지 않았다.

운영은 내부망·폐쇄망이며 애플리케이션의 인터넷 직접 연결을 허용하지 않는다. Graph/Outlook API, Microsoft 365 OAuth 및 메일함 접근은 범위에서 제외한다. 향후 메일 발송 경로는 사내 SMTP Relay를 대상으로 하며, 개발은 Mock/Mailpit으로 제한한다. 실제 SMTP 접속과 발송은 승인된 환경에서만 가능하다. 상세 범위는 [로드맵](ROADMAP.md#네트워크-및-메일-설계-확정)을 참고한다.

## STEP 6 · Offense와 매핑

사내 전달 기준은 QRadar 7.5.0 UP14, REST API 27.0이다. API 연결·응답, AQL 실행 권한과 Chrome 동작은 사용자 확인 사항이다. 개발 시험은 합성 데이터와 모의 HTTP로 제한한다. 기존 설정 화면의 URL, SEC, Version, SSL 검증, Timeout과 오류 진단을 사용한다. 자동 대체는 없다.

1. 로그소스 관리에서 ID·이름·유형과 시스템을 확인한다. 미매핑 검색 후 복수 선택으로 시스템을 지정한다. 다른 정책에 연결된 소스를 이동하려면 먼저 연결을 해제한다. 일괄 작업 중 하나라도 실패하면 모두 취소한다.
2. 탐지 정책 관리에서 시스템을 펼쳐 하위 정책을 편집한다. 복제본은 비활성으로 시작하고 직접 연결 룰은 복사하지 않는다. Description 키워드를 등록한 시스템에서는 활성 하위 정책만 평가한다. 포함 또는 전체 일치 비교는 대소문자를 구분하지 않는다. 제외 키워드는 하나라도 포함되면 탈락한다. 복수 조건은 AND 또는 OR로 결합한다. 등록된 Description 조건이 없는 기존 시스템만 STEP 3 룰 분류를 유지한다.
3. **Description 매핑 테스트**는 입력한 소스 ID와 설명으로 저장된 조건을 시험한다. 미등록·미매핑, 소스 누락, 시스템 충돌, 불일치, 복수 정책 일치 시 임의로 선택하지 않는다. 제외 룰은 먼저 걸러낸다. 활성 시스템과 정책은 각각 하나만 선택한다. 로그소스 범위가 충돌하면 조회를 보류한다.
4. 탐지 현황에서 start_time 기준 KST 기간, ID, Description, Type, Source, 로그소스 ID와 QRadar 상태를 입력한다. 목록은 Range 단위로 요청하며 상세 조건은 해당 페이지에 적용한다. 일치 결과가 없어도 다음 페이지가 있을 수 있다. ID 지정은 상세 API를 사용한다. 미리보기와 승인 시 분류·정책·연동 범위를 대조한다. 저장한 건은 별도 목록에서 검색하며 최근 30회 작업을 Trace ID로 구분한다.
5. 승인을 거쳐 상세 응답을 저장한다. 전체 필드의 시각은 KST, 원본 JSON은 반환값을 표시한다. 이전 버전은 원본이 없을 수 있다. 필수 ID·발생 시각 오류는 저장하지 않는다. 룰 또는 AQL이 없으면 분류만 완료하고 대상자 조회를 보류한다. 원본과 정책이 같은 완료 건은 중복으로 처리한다.
6. 상세에서 수동 정책 지정 또는 자동 재분류를 선택하고 사유와 확인을 입력한다. 재검토 상태에서는 과거 소명 건을 숨긴다. 재수집 때 시스템과 정책, 기존 대상자·룰 범위가 다시 일치해야 처리할 수 있다. 과거 자료는 다른 정책으로 이관하지 않는다. DB별 단일 콘솔을 전제로 하며 Mock과 Real 및 서로 다른 콘솔은 DB를 분리한다.

### 제한된 Mock 직접 실행과 필드

로그 추출 설정에서 **AQL 직접 실행 · Mock**을 열면 정책을 저장하지 않고 시험한다. 정책 편집에서도 같은 미리보기와 실행 기능을 사용한다. Raw는 기존 제한 SELECT 문법과 열·별칭을 지원한다. Summary 시연 예시는 아래와 같다. 정책의 사용자 ID 기준으로 범위를 검증한 Mock 행만 집계한다. 결과 열을 체크해 두 필드 목록을 각각 저장한다. 실제 Ariel 집계 문법, 운영 지표와 소명자료 반영은 확정 전이다.

```sql
SELECT user_id, COUNT(*) AS total FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id START '{{start_time}}' STOP '{{end_time}}'
```

### API 27.0 사내 검증 목록

- 목록·상세 필드 차이, 추가 키, null, log_sources 객체·숫자 배열, 룰과 소스의 연결 근거, logsource type ID·이름 확인
- start_time 필터와 Range 마지막 페이지, 갱신 중 순서, first/last_persisted_time 및 close_time 단위·누락·경계, KST 대조
- offense_type 및 offense_source의 의미와 도메인별 가시성, 상태·카테고리·각종 카운트 자료형 대조
- 실제 Raw 결과의 offense_id, rule_id, logsourceid 및 사용자 열·별칭, LIMIT와 정리 권한 확인
- 인증·관리자 역할, 원본 열람과 보존 기간, 사내 반입 승인과 VDI 재시작·복원 확인 전 합성 데이터만 사용

## STEP 4 탐지 현황 수동 수집

1. **탐지 현황 → QRadar 수동 수집**에서 시작·종료 시각과 선택적 Offense ID를 입력한다. 미리보기는 읽기 전용 조회와 분류 결과를 표시하며 사용자·IP 등 민감한 원본 필드는 반환하지 않는다.
2. 목록에서 수집할 Offense를 선택하고 검토 확인을 거친 뒤 **명시적으로 승인하고 수집 시작**을 눌러야 수집 작업이 시작된다. 미리보기만으로는 수집하지 않는다.
3. Mock 모드는 기존 가상 클라이언트를 사용한다. Real 모드는 현재 적용된 연결 설정, SSL 인증서 검증과 제한을 사용해 Offense 및 Ariel API를 호출한다. Real 실패 시 Mock으로 전환하지 않는다. 자동 수집 스케줄러는 없다.
4. 화면의 작업 ID·Trace ID·결과 건수와 Offense별 사유를 확인한다. 로컬 로그는 실행 데이터 경로의 `logs\collection.log`, `logs\aql.log`, `logs\error.log`에서 같은 Trace ID로 대조한다. 경로와 반출 주의는 [장애 대응 안내](TROUBLESHOOTING.md)를 따른다.
5. 수집 결과는 로컬 애플리케이션 DB에 저장된다. 보존 기간 설정은 정책 값만 저장하며 자동 삭제는 비활성화되어 있다. 실제 수집 전 승인된 로컬 데이터 영역, 접근 통제 및 보존 절차를 확인한다.

브라우저 API 흐름은 `POST /api/v1/collection/preview` → 사용자가 선택 및 확인 → `POST /api/v1/collection/runs` 순서다. 작업은 `GET /api/v1/collection/runs/{id}`로 조회한다. Preview는 10분 뒤 만료되고 한 번만 사용할 수 있으며, 조회 범위·분류·모드가 달라지면 작업을 거부한다.

Windows Portable 기본 접속 주소는 [127.0.0.1:8000](http://127.0.0.1:8000/integrations)이다. 아래 개발 환경의 5173 주소는 Portable 웹 포트로 대체한다. 사설 CA는 설정 화면 또는 데이터 경로의 config/ca.pem에 지정한다. API 연동 설정의 **VDI 사전 점검**에서 로컬 환경과 TCP·인증서 점검을 각각 실행할 수 있다. QRadar 네트워크 점검은 Real 모드에서 저장된 Console 주소와 정확히 일치하는 대상에만 허용하며, 임의 주소는 거부한다. 점검 요청에는 토큰을 전송하지 않는다. Docker 전용 명령은 Windows 직접 실행 시 생략한다.

## 1. 사전 준비

- 승인된 단말과 콘솔 FQDN, 포트, 신뢰할 CA 체인, 시험 가능 시간, 조회해도 되는 Offense 한 건과 사용자 식별 기준을 담당자와 확인한다. 로컬 웹에는 사용자 인증이 없다. 개인 전용 단말의 루프백에서 단일 백엔드 프로세스로 실행하고 포트 공개, 화면 녹화, HAR 저장, 디버그 로그를 끈다. 설정은 같은 서버에 접속한 화면이 공유한다.
- QRadar 관리자가 관리 화면의 **Authorized Services**에서 시험 전용 서비스에 짧은 만료 기간을 정하고 사용자 역할과 보안 프로파일을 제한해 토큰을 발급한다. 배포 유형과 설치 버전에 따라 메뉴와 권한 이름이 다를 수 있다. [IBM 서비스 토큰 안내](https://www.ibm.com/docs/en/qradar-on-cloud?topic=tokens-adding-authorized-service-token)를 참고한다.
- 버전, 허용 범위의 Offense, 로그소스, 룰 조회와 승인된 이벤트 검색 및 자신이 만든 검색의 취소·정리에 필요한 권한을 개별 확인한다. Offense 종료, 룰·소스 수정, 관리 권한은 요청하지 않는다. 권한 분리가 어려우면 해당 시험을 보류하고 관리자와 협의한다.
- Git 저장소, 채팅, 명령행 인수, 정책 AQL, 시연 데이터, 캡처에 토큰·실제 사용자 값·운영 로그를 넣지 않는다. 실제 명칭이 들어 있는 카탈로그 등록에는 별도로 허용된 로컬 DB를 사용한다. 가상 ID가 운영 ID와 겹치면 기존 매핑을 신뢰하지 말고 분리한 DB에서 다시 검토한다.

## 2. 네트워크 및 인증서

[실행 방법](../README.md)에 따라 시작한다. 다음 PowerShell 명령의 가상 주소를 승인된 콘솔의 DNS 이름으로 교체한다. 아래 연결 확인은 현장에서만 실행한다. 첫 두 명령은 호스트에서, 마지막 명령은 실제 송신 주체인 백엔드 컨테이너에서 DNS와 TCP 연결을 검사한다. 토큰은 사용하지 않는다.

```powershell
$consoleHost = 'console.example.invalid'
Resolve-DnsName $consoleHost
Test-NetConnection -ComputerName $consoleHost -Port 443
docker compose exec -T backend python -c "import socket,sys; s=socket.create_connection((sys.argv[1],443),5); s.close(); print('TCP OK')" $consoleHost
```

사설 CA라면 관리자가 제공한 **공개 CA PEM**을 설정 화면의 사용자 정의 CA 인증서에 입력한다. 개인 키를 포함하지 않는다. SSL 검증은 기본으로 켜져 있다. 이름 불일치, 누락된 중간 인증서, 만료 문제는 해당 원인을 해결한다. 검증을 끄면 서버 신원을 확인할 수 없으므로 운영 시험에서 끄지 않는다.

재시작 후에도 CA가 필요하면 호스트의 `secrets/ca.pem`을 아래처럼 무시 대상 파일 `secrets/ca.compose.yaml`을 이용해 읽기 전용으로 마운트한다. 경로는 첫 Compose 파일 기준이다. `QRADAR_CA_FILE`은 백엔드에서 읽을 수 있는 경로다.

```yaml
services:
  backend:
    volumes:
      - ./secrets/ca.pem:/run/qrm/ca.pem:ro
    environment:
      QRADAR_CA_FILE: /run/qrm/ca.pem
```

```powershell
docker compose -f compose.yaml -f secrets/ca.compose.yaml up -d --wait
docker compose exec -T backend python -c "import socket,ssl,os,sys; h=sys.argv[1]; c=ssl.create_default_context(cafile=os.getenv('QRADAR_CA_FILE') or None); s=c.wrap_socket(socket.create_connection((h,443),5),server_hostname=h); print(s.version()); s.close()" $consoleHost
```

화면에만 입력한 CA는 독립 실행한 위 TLS 검사 프로세스에서 볼 수 없다. 이 경우 설정 적용 후 인증·버전 요청으로 검증한다. 컨테이너에서만 실패하면 Docker DNS, VPN 라우팅, 방화벽 허용 주소를 확인한다. 클라이언트는 환경 프록시와 리다이렉트를 따라가지 않는다.

## 3. 연결 적용 및 버전 확인

1. **시스템 관리 → API 연동 설정**에서 Mock 상태로 인증·버전과 Offense `7001`을 먼저 확인한다. 이 단계에서는 외부 요청이 없다.
2. Real을 선택하고 `https://console.example.invalid` 형식의 콘솔 원점만 입력한다. 필요하면 포트를 지정하고 `/api`, 계정, 쿼리 문자열은 붙이지 않는다. 버전은 비워 둔다. 자동 수집은 꺼 둔다.
3. 전용 토큰은 비밀 관리 도구로 백엔드 환경변수 `QRADAR_SEC_TOKEN`에 주입하거나 로컬 화면의 비밀번호 칸을 통해 서버 메모리에만 적용한다. 환경변수를 쓸 때는 같은 콘솔의 `QRADAR_CONSOLE_URL`도 함께 지정한다. 저장된 토큰과 CA 본문은 다시 반환하지 않는다. 주소 변경 시 이전 토큰을 이어받지 않는다. 개발 서버를 공유하거나 브라우저 자동 완성에 저장하지 않는다.
4. **설정 적용**은 연결을 실행하지 않는다. **인증 · 버전 → Real 테스트 실행**으로 `SEC` 헤더를 보내고 `Version` 없이 [지원 버전 목록](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--help-versions-GET.html)을 확인한다. 제거된 버전은 표시하지 않는다. 콘솔의 대화형 API 문서와 대조해 지원 중인 버전을 선택해 입력하고 다시 적용한다. 이 조회의 성공만으로 개별 API의 접근 권한을 판단할 수 없다. [IBM 인증 및 버전 안내](https://www.ibm.com/docs/en/qradar-common?topic=api-endpoint-documentation-supported-versions)를 참고한다.
5. 나머지 요청에는 `SEC`, `Version`, `Accept: application/json`을 보낸다. 연결 기본 제한은 5초, 검색은 20초, 결과는 10건, 조회 기간은 60분이다. 처음에는 결과 1~5건과 짧은 정책 기간을 사용한다. 설정 상한은 각각 30초, 120초, 100건, 1,440분이다. 자동 수집 설정과 주기(기본 30분)는 값만 보관하고 예약 작업은 실행하지 않는다.

화면 설정은 현재 서버 프로세스에서만 유효하다. 재시작하면 `QRADAR_MODE`(기본 `mock`), `QRADAR_CONSOLE_URL`, `QRADAR_VERSION`, `QRADAR_SEC_TOKEN`, `QRADAR_CA_FILE`과 기본 제한으로 초기화된다. 환경변수가 컨테이너 관리자에게 보일 수 있다. `docker inspect`와 값이 펼쳐진 Compose 설정을 공유하지 않는다.

## 4. Offense 구조와 카탈로그

- **Offense**에서 ID를 비우면 [목록](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--siem-offenses-GET.html)을 `sort=-start_time`과 `Range`로 최대 5건 조회한다. 승인된 숫자 ID를 입력하면 [상세](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--siem-offenses-offense_id-GET.html)를 한 건 조회한다. 경로, HTTP 상태, 소요 시간, 건수, 필드 목록, 첫 JSON 구조와 내부 정규화 결과를 비교한다. Mock은 HTTP 상태가 없다.
- `id`, `rules[].id`, `log_sources[].id`, `offense_type`, `start_time`, `last_updated_time`을 확인한다. Unix 밀리초는 UTC로 표시한다. `offense_source`는 존재 여부만 마스킹해 표시한다. 실제 값과 사용자 ID의 관계는 QRadar의 승인된 화면에서 확인한다. 누락된 ID, 시간 단위, 룰 종류와 소스 관계를 임의로 보정하지 않는다. 배열 순서로 룰과 소스를 연결하지 않는다.
- **로그소스**와 **룰**에서 각각 [로그소스 목록](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--config-event_sources-log_source_management-log_sources-GET.html)과 [룰 목록](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--analytics-rules-GET.html)의 `id,name`을 확인한다. 조회 시작 위치는 0부터이며 다음 페이지는 설정한 건수만큼 더한다. 신규·변경·동일과 매핑 여부를 비교한다.
- **선택 등록**만 로컬 DB에 신규 ID와 이름을 쓴다. 서버가 해당 페이지를 다시 조회한다. 변경된 기존 이름과 사용자 설정은 덮어쓰지 않는다. **로그소스 관리**에서 행위 유형과 시스템을 지정하고 **탐지 정책 관리**에서 소스를 연결한다. **QRadar 룰 매핑**에서 업무 룰을 확인하여 정책에 직접 매핑한다. 기존 매핑과 ID 충돌을 먼저 해결한다.
- 기본 Notification과 기본 Offense는 운영 콘솔에서 생성 근거를 확인하고 **정책 관리 → 탐지 예외 관리**에 Rule ID, Rule Name, Log Source ID, 탐지명 키워드와 사유를 입력해 활성화한다. 한 조건 안의 입력값은 모두 일치해야 하고 Rule ID 지정 조건이 우선한다. 기본 룰과 업무 룰이 섞인 건은 남은 업무 룰과 정책 범위를 따로 확인한다. 미등록 업무 룰은 미분류다. Mock의 기본 탐지 ID나 이름을 운영 기준으로 쓰지 않는다.

## 5. 정책별 Ariel 시험

**탐지 정책 관리 → 수정**에서 사용자 ID·이름 필드와 **QRadar 반환 필드 매핑**의 로그 발생 시간, 로그소스 식별, 출발지 IP, 원본 로그 및 추가 필드를 지정한다. 사용자 정의 매핑은 `{"event_kind":"event_label"}`처럼 내부 키와 반환 열 이름을 적는다. 아래는 합성 필드 예시다. 현장에서 실제 열 이름과 대소문자, 별칭을 확인한다. 처음에는 필요한 최소 열만 선택한다.

**Offense ID 방식**은 원본 조회 방식을 Offense로 설정한다.

```sql
SELECT "user_id", "user_name", logsourceid FROM events
WHERE INOFFENSE({{offense_id}}) AND logsourceid IN ({{logsource_ids}})
START '{{start_time}}' STOP '{{end_time}}'
```

**User ID 방식**은 사용자 조건을 사용한다. 비교 열은 정책의 사용자 ID 필드와 같아야 한다.

```sql
SELECT "user_id", "user_name", logsourceid FROM events
WHERE logsourceid IN ({{logsource_ids}}) AND "user_id" = '{{user_id}}'
START '{{start_time}}' STOP '{{end_time}}'
```

1. 기간, 최대 결과, 타임아웃을 작게 설정한다. 단일 소스는 `logsourceid = {{logsource_id}}`, 출발지 조건은 `AND sourceip = '{{source_ip}}'`를 사용할 수 있다. 허용 문법은 [STEP 3](STEP3.md)의 제한된 SELECT다. 기간과 건수는 서버가 검사하며 LIMIT는 직접 넣지 않는다.
2. **API 연동 설정 → Ariel 검색**에서 두 방식 모두 Offense ID와 연결된 활성 정책을 선택한다. 사용자 방식에서만 User ID를 지정하고 필요 시 출발지 IP를 입력한다. 사용자 방식도 Offense 상세로 기준 시간과 허용 소스를 확인한다. 정책 기간이 연동 상한을 넘으면 미리보기를 거부한다. 기본 시간 창은 Offense 시작 시각 직전 정책 기간부터 시작 시각까지다. UTC로 렌더링하므로 콘솔 시간대, 이벤트 발생 시각과 STOP 경계 포함 여부를 확인한다.
3. **AQL 미리보기**를 누르면 Offense와 정책을 읽고 AQL 검색은 실행하지 않는다. 화면에 Offense·정책·룰, 사용자·출발지 IP, 허용 Log Source ID, UTC 시작·종료 시각, 결과 제한, Timeout과 최종 실행 AQL을 표시한다. AQL에는 서버가 강제하는 허용 로그소스 조건과 `LIMIT`가 포함된다. 미리보기 토큰은 프로세스 메모리에만 보관되고 2분 후 만료된다.
4. 범위와 쿼리를 직접 검토한 뒤 체크박스에 동의하고 **승인하고 Ariel 검색 실행**을 눌러야 한다. 확인 시 연결 설정과 정책 전체, Offense 룰·로그소스·발생 시각·분류 입력 및 렌더링 결과를 다시 비교한다. 하나라도 바뀌었거나 토큰이 만료·재사용되면 검색을 거부하며, 새 미리보기가 필요하다. 기존 `/integration/probe`의 Ariel 직접 실행은 차단되어 있다.
5. 승인된 요청만 백엔드 프로세스당 한 번에 한 건 실행한다. 서버는 미리보기와 동일한 AQL을 [검색 생성](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--ariel-searches-POST.html)에 전달하고 [상태 확인](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--ariel-searches-search_id-GET.html)을 반복한다. 완료되면 [결과](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--ariel-searches-search_id-results-GET.html)를 조회한다. 미완료 검색은 [취소](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--ariel-searches-search_id-POST.html)를 시도하고 이번 요청이 생성한 검색만 [정리](https://ibmsecuritydocs.github.io/qradar_api_20.0/20.0--ariel-searches-search_id-DELETE.html)한다. QRadar 운영 설정이나 Offense 상태를 변경하는 경로는 없다.
6. 응답 필드, 마스킹된 구조, 매핑별 값이 있는 행 수와 검증 결과를 확인한다. 사용자 ID·이름 누락, 같은 ID의 이름 충돌, 요청 사용자 불일치와 범위 밖 소스는 실패 처리한다. 실패 시 열 이름을 확인해 정책을 수정한다. Offense 방식에서는 복수 사용자를 구분해 인원수만 센다. **이 연동 설정의 진단용 Ariel 검색**은 소명 대상이나 원본 로그를 저장하지 않으며, 실제 저장이 필요한 업무 수집은 위의 STEP 4 절차에서만 실행한다.

## 6. 진단 결과 내보내기

진단 결과에서 **진단 결과 내보내기**를 선택하면 반출 전에 JSON 미리보기를 표시한다. 파일에는 진단 종류, 고정된 API 경로, 상태 코드, 소요 시간, 건수, Trace ID, 응답 필드명과 값이 마스킹된 구조만 포함한다. Offense ID, 호출별 동적 경로, 정규화 값, 원본 응답, AQL과 오류 상세는 내보내지 않는다. Trace ID는 별도로 복사할 수 있다.

필드명이나 구조 키가 내부 호스트·정책·사용자 정보를 노출할 수 있으므로 미리보기를 직접 확인하고 승인된 환경에서만 복사하거나 다운로드한다. 자동 마스킹은 회사의 자료 반출 승인을 대신하지 않는다.

## 7. 실패 대응과 종료

| 표시 | 조치 |
| --- | --- |
| 401 | 토큰 만료, 폐기, 콘솔과의 일치 여부를 확인한다. 토큰을 출력하지 않는다. |
| 403 | 해당 API의 역할과 보안 프로파일 범위를 확인한다. |
| 404 | 콘솔 주소, 설치 버전의 API 경로, ID와 접근 범위를 확인한다. |
| 429 | 반복 클릭을 멈추고 관리자와 재시도 간격을 확인한다. |
| 5xx | 시험을 중단하고 발생 시간, 경로, 코드만 관리자에게 전달한다. |
| 연결 실패 / 인증서 오류 | 호스트·컨테이너 DNS, 포트, 네트워크 경로, 인증서 체인과 이름을 점검한다. |
| 시간 초과 / 정리 실패 | 호출 내역에서 생성·취소·삭제 상태를 확인한다. 생성 응답을 받기 전 끊기면 검색 ID를 알 수 없다. 재실행 전 관리자가 잔여 검색을 확인한다. |
| 응답 형식·범위 오류 / 결과 없음 | 버전, Content-Type, 필드명, 권한, 시간대, 소스와 정책 매핑을 재검토한다. 2 MB 응답 상한을 넘으면 열과 건수를 줄인다. |

시험 결과에는 성공 여부와 상태 코드, 소요 시간, 승인된 필드명과 미확정 사항만 기록한다. 진단 조회는 응답 원본을 저장하지 않는다. 승인 수집은 상세 원본을 저장하며 콘솔과 중간 장비는 AQL이나 요청 URL을 기록할 수 있다. 운영 데이터를 Mock이나 테스트 코드에 옮기지 않는다.

**복귀** 시 검색 정리를 확인한 뒤 Mock을 선택하고 저장된 토큰과 사용자 CA 지우기를 체크한다. URL과 버전을 비우고 SSL 검증을 켜고 자동 수집을 꺼서 적용한다. 외부 주입한 값도 제거하고 `QRADAR_MODE=mock`으로 되돌린 뒤 `docker compose up -d --force-recreate --wait backend frontend`로 반영한다. 시험용 토큰은 관리자에게 폐기를 요청한다. 다시 열어 Mock 표시와 인증·버전의 Mock 응답을 확인한다. 선택 등록했던 로컬 설정과 가상 탐지 이력은 유지된다.

## 7. 로컬 진단 API

| 경로 | 용도 |
| --- | --- |
| GET / PUT `/api/v1/integration/settings` | 공개 가능한 설정 조회 및 프로세스 내 설정 적용 |
| POST `/api/v1/integration/probe` | `mode`와 `kind`(auth, offenses, sources, rules)별 진단. Ariel 직접 실행은 거부 |
| POST `/api/v1/integration/ariel/preview` | Offense·정책을 확인하고 실행 AQL·대상·범위 미리보기. 검색은 실행하지 않음 |
| POST `/api/v1/integration/ariel/confirm` | 만료·일회성 미리보기를 재검증하고 명시적으로 승인된 Ariel 검색 실행 |
| POST `/api/v1/integration/register` | 해당 페이지에서 선택한 신규 룰 또는 로그소스만 등록 |
| POST `/api/v1/offenses/scenario` | 등록한 룰과 소스로 가상 Offense 한 건 생성 |
| POST `/api/v1/collection/preview` | Offense 미리보기 및 분류. 업무 데이터 저장 없이 일회용 미리보기 기록만 생성 |
| POST `/api/v1/collection/runs` | 명시적 확인이 포함된 선택 Offense 수집 작업 시작 |
| GET `/api/v1/collection/runs/{id}`, `/api/v1/collection/status` | 진행률·건수·실패 사유·Trace ID 조회 |
| GET / PUT `/api/v1/collection/retention` | 로그 보존 기간 설정. 자동 삭제는 지원하지 않음 |

참고 링크의 IBM API 20.0은 구현 시 요청 형태를 대조한 문서 버전이다. 현장 전달 버전은 27.0이다. [IBM API 문서 모음](https://ibmsecuritydocs.github.io/)에서 현장 버전의 경로와 응답 구조를 다시 확인한다.
