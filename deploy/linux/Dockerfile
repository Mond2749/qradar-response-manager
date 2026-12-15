FROM eclipse-temurin:21-jdk-jammy AS java
FROM qrm-vdi-api:0.1.0-diag AS deps
FROM qrm-postgres:1.0.0-rc.2-hotfix.9 AS pgtools
RUN set -eu; mkdir -p /opt/pgdump/lib; cp /usr/lib/postgresql/*/bin/pg_dump /opt/pgdump/; \
    ldd /opt/pgdump/pg_dump | awk '/=> \// && $1 !~ /^lib(c|m|resolv)\.so/ {print $3}' | xargs -r cp -L -t /opt/pgdump/lib/
FROM python:3.14.11-slim
COPY --from=pgtools /opt/pgdump/lib /opt/pgdump/lib
COPY --from=pgtools /opt/pgdump/pg_dump /usr/local/bin/pg_dump
RUN LD_LIBRARY_PATH=/opt/pgdump/lib pg_dump --version
COPY --from=deps /usr/local/ /usr/local/
COPY --from=java /opt/java/openjdk /opt/java/openjdk
ENV QRM_JAVA_HOME=/opt/java/openjdk QRM_JDBC_DRIVER_DIR=/srv/drivers QRM_STATIC_DIR=/srv/www QRM_SWAGGER_DIR=/srv/swagger PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/backend
COPY backend/ ./
COPY entry.py .
COPY www /srv/www
COPY swagger /srv/swagger
COPY drivers /srv/drivers
RUN mkdir /data && chown 10001 /data && /opt/java/openjdk/bin/javac -version && python -m pip check
USER 10001
CMD ["python","entry.py"]
