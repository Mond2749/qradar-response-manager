# 배포 및 검증 절차

## Windows Portable v1.0.0-rc.2-hotfix.9

원본 프로젝트에서 버전과 의존성 캐시를 확인한다. 준비된 오프라인 런타임 경로를 QRM_PACKAGE_RUNTIME에, 새 출력 경로를 QRM_RC_BUILD에 지정한다. `npm.cmd run build --prefix frontend`, `python deploy/check_version.py`, `python deploy/release.py --rc-portable` 순으로 실행한다. 패키지는 windows 하위에 생성한다. portable.example.json에서 초기 portable.json을 만들며 현장 설정은 포함하지 않는다.

SHA256SUMS.txt 대조 후 빈 디렉터리에 풀고 `preflight.bat -Mock`, `start.bat -Mock`으로 시작한다. 포트 충돌은 기동 전 추출본의 portable.json에서 해결한다. 종료는 `stop.bat -Mock`이다. 백업·재승인 절차는 HANDOVER.md를 확인한다. 아래 Linux 절차는 이전 판 기록이며 이번에 Linux 이미지를 생성하지 않았다.

대상은 전용 linux/amd64 서버다. 재현 시험은 Windows Docker Desktop의 Linux 엔진에서 수행했다. Rocky 자체, SELinux 정책, 외부 DNS, NTP, 사내 CA와 방화벽은 미검증이다.

1. 오프라인 반입 전에 OS 업데이트와 Docker Engine 및 Compose v2를 승인된 경로에서 준비한다. 배포본은 OS와 Docker 설치 파일을 포함하지 않는다. 전용 계정과 제한된 운영 디렉터리, 시각 동기화, 충분한 디스크를 확보한다.
2. SHA256SUMS.txt와 별도 전달한 해시를 확인하고 tar.gz를 빈 디렉터리에서 푼다. 내부에서 sha256sum -c FILES.sha256, docker load -i images.tar를 실행한다. imageids.txt와 docker image inspect 결과를 비교한다.
3. umask 077로 secrets 및 certs 폴더를 만든다. secrets/database.pwd에 임의의 장문 DB 암호를 기록한다. DB와 Backend의 secret 마운트에서만 읽도록 소유권과 ACL을 설정한다. Backend UID는 10001이다. SELinux 라벨과 권한을 검증한다. certs/tls.crt와 certs/tls.key에 운영자가 승인한 서버 인증서 체인과 개인키를 둔다. 개인키는 패키지에 포함하지 않는다.
4. 기본 노출은 127.0.0.1:8443이다. 승인된 관리망에 한해 QRM_BIND와 QRM_PORT를 조정한다. PostgreSQL과 API의 호스트 포트는 열지 않는다. QRM_PROFILE은 기본 empty다. 합성 검증만 별도 Compose 프로젝트 이름으로 QRM_PROFILE=mock을 사용한다. 프로필마다 데이터 볼륨, secret, 포트를 분리한다.
5. docker compose up -d --no-build --pull never --wait 실행 시 마이그레이션 후 단일 API 프로세스의 스케줄러와 Nginx가 기동한다. HTTPS 화면을 처음 열고 docker compose exec backend cat /data/setup-empty.key로 로컬에서만 설정 키를 읽는다. Mock은 setup-mock.key다. 관리자 생성 후 키 파일이 사라지는지 확인한다.
6. QRadar, SMTP, JDBC는 별도 허용 호스트와 신뢰 체인이 필요하다. 로컬 Mailpit을 운영 구성에 포함하지 않는다. 실제 접속 권한은 별도 승인한다. 예약 수집과 실제 발송은 검증 중 끈다.
7. 변경 전 docker compose stop nginx backend로 쓰기를 중지한다. docker compose exec -T postgres pg_dump -U qrm -Fc qrm > before.dump 후 sha256sum before.dump와 pg_restore -l을 확인한다. 이 DB에 첨부와 승인본도 있다. 별도 암호화된 저장소에 보관한다. TLS 키·인증서·DB 비밀번호·호스트 설정은 분리하고 접근권한과 키 복구 담당자를 별도 지정한다. SMTP·QRadar·JDBC 연결 비밀은 재시작 시 다시 입력한다.
8. 복구 전 현재 DB도 새 파일에 백업한다. 별도 프로젝트의 빈 검증 DB를 만든다. docker compose exec -T postgres pg_restore -U qrm --exit-on-error --single-transaction -d restore_check < before.dump로 복원한다. 마이그레이션 버전, 대상·로그·감사 건수, 승인본과 첨부 해시를 대조한다. 롤백은 이전 이미지와 해당 버전의 검증된 덤프를 별도 볼륨에 복원한 뒤 전환한다. 운영 볼륨을 삭제하거나 무조건 downgrade하지 않는다.

## 환경 및 업데이트 확인

Windows는 portable.json, Linux는 Compose 환경 변수에서 QRM_ENVIRONMENT를 사용한다. 기본 empty 프로필은 validation이다. Mock 프로필은 mock으로 고정한다. production은 별도 승인과 독립 DB가 필요하다. Mock에서는 실제 QRadar·JDBC를 사용할 수 없다. 검증 서버에서는 외부 SMTP가 차단된다. QRM_REPLY_EVIDENCE를 문자열 1로 지정한 경우에만 UTF-8 TXT 증빙을 차수당 하나씩 최대 64 KiB까지 받는다. 기본값은 꺼짐이다.

Windows 업데이트 전 작업과 발송을 중지하고 기존 버전에서 백업한다. 백업 해시, DB 버전, 승인본 첨부 해시와 건수를 기록한다. DPAPI 보호 파일은 사용자·호스트 복구 절차와 함께 별도 보관한다. 신규 경로의 별도 포트에서 복원 사본만 마이그레이션한다. 실패 시 신규 인스턴스를 중지하고 원본 DB와 이전 배포본을 유지한다. 신규 DB를 이전 버전에서 직접 열지 않는다.

한 DB에는 한 인스턴스와 한 API 프로세스를 배치한다. 실제 QRadar 연결이 필요한 중단 작업은 재시작 후 동일 콘솔의 보안 설정을 복원해야 재개된다. AQL 결과가 상한에 도달하거나 페이지가 불완전하면 점검 대상으로 둔다. 원본을 수집한 건의 재시도는 작업 실행 이력을 사용한다. 기존 Offense에 추가된 이벤트는 자동 수집하지 않는다.
