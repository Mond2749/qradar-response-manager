from alembic import context

from app.core.config import Settings
from app.database import engine_for
from app.models import Base

engine = engine_for(Settings())
if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        import os
        from sqlalchemy import inspect, select
        from app.models import Control
        with connection.begin():
            if inspect(connection).has_table("rc_control"):
                deployment = connection.scalar(select(Control.data).where(Control.key=="deployment"))
                expected = os.getenv("QRM_ENVIRONMENT","validation") if os.getenv("QRM_PROFILE")=="empty" else "mock"
                if deployment and deployment["environment"]!=expected:
                    raise RuntimeError("DB 실행 환경 불일치 · Migration 중단")
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
