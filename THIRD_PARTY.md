# 제3자 구성요소 · v1.0.0-rc.2-hotfix.9

SBOM.json은 Windows 런타임, Python, npm, Linux 이미지 목록을 담는다. Linux 실행 Python 목록은 python-sbom.json, OS 패키지 및 고지는 이미지와 동봉한 저작권 파일을 확인한다. Windows ZIP 내부 DEPENDENCIES.json의 Docker 항목은 기존 빌드 캐시 정보이므로 Linux RC 이미지 검증에는 별도 SBOM.json 및 imageids.txt를 사용한다.

- [Eclipse Temurin FAQ](https://adoptium.net/docs/faq/)에서 GPLv2와 Classpath Exception 조건을 확인했다. Linux JDK의 legal 디렉터리를 유지한다. 외부 재배포 전에 해당 빌드에 대응하는 소스 제공 방식과 고지 의무를 검토해야 한다. Windows에 개발용 IDE 런타임은 포함하지 않았다.
- [pgJDBC LICENSE](https://github.com/pgjdbc/pgjdbc/blob/master/LICENSE)의 바이너리 재배포 고지를 참조한다. 드라이버 42.7.15의 원본 LICENSE와 라이브러리 고지를 Linux 아카이브와 JAR에 보존한다. 다른 DB의 상용 드라이버를 포함하지 않았다.
- PostgreSQL, Nginx, Python, Debian, Alpine, Pretendard 및 npm·Python 의존성은 각각의 배포 조건을 따른다. 소스 공개 권한과 전체 이미지·바이너리 재배포 적합성은 미확정이다. 프로젝트 LICENSE는 정하지 않았다.
