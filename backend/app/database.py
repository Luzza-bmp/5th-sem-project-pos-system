
from collections.abc import Generator
from typing import Any
import uuid

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str):
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _apply_rls_context_on_begin(session: Session, _transaction, connection) -> None:
    if connection.dialect.name != "postgresql":
        return

    uid = session.info.get("rls_user_id")
    if uid:
        connection.execute(
            text("SELECT set_config('app.current_user_id', :uid, true)"),
            {"uid": str(uid)},
        )

    creating_store_id = session.info.get("rls_creating_store_id")
    if creating_store_id:
        connection.execute(
            text("SELECT set_config('app.creating_store_id', :sid, true)"),
            {"sid": str(creating_store_id)},
        )


def set_rls_user_context(db: Session, user_id: uuid.UUID | str) -> None:
    uid = str(user_id)
    db.info["rls_user_id"] = uid
    if db.bind is not None and db.bind.dialect.name == "postgresql" and db.in_transaction():
        db.execute(
            text("SELECT set_config('app.current_user_id', :uid, true)"),
            {"uid": uid},
        )


def set_rls_creating_store_context(db: Session, store_id: uuid.UUID | str | None) -> None:
    if store_id is None:
        db.info.pop("rls_creating_store_id", None)
        return

    sid = str(store_id)
    db.info["rls_creating_store_id"] = sid
    if db.bind is not None and db.bind.dialect.name == "postgresql" and db.in_transaction():
        db.execute(
            text("SELECT set_config('app.creating_store_id', :sid, true)"),
            {"sid": sid},
        )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
