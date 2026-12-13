from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import URL, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .core.config import Settings


def engine_for(settings: Settings):
    url = URL.create(
        "postgresql+psycopg", username=settings.postgres_user,
        password=settings.postgres_password, host=settings.postgres_host,
        port=settings.postgres_port, database=settings.postgres_db,
    )
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout":5}, hide_parameters=True)


def session(request: Request):
    with Session(request.app.state.engine, expire_on_commit=False) as db:
        try:
            # 명단 교체, 수집, 설정 변경을 같은 순서로 처리한다.
            if request.method != "GET" and db.get_bind().dialect.name == "postgresql":
                db.connection().exec_driver_sql("SELECT pg_advisory_xact_lock(710301)")
            yield db
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(409, "중복된 값이거나 연결된 데이터가 있습니다.") from exc


DB = Annotated[Session, Depends(session, scope="function")]


def require(db: Session, model, key):
    row = db.get(model, key)
    if row is None:
        raise HTTPException(404)
    return row
