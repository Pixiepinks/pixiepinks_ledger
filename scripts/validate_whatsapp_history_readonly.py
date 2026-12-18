"""Aggregate-only conversation readiness. No application startup or provider clients."""
import json
from contextlib import contextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import func, inspect, text
from sqlalchemy.orm import Session

from database import engine
from history_identity import conflicts
from models import WhatsAppConversation as Chat, WhatsAppConversationMessage as M
from models import WhatsAppMessageAttachment as A
from settings import settings


@contextmanager
def readonly(connection):
    dialect = connection.dialect.name
    if dialect not in ("postgresql", "sqlite"):
        raise RuntimeError("Unsupported database")
    with connection.begin():
        if dialect == "postgresql":
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout='30s'")
            connection.exec_driver_sql("SET LOCAL lock_timeout='2s'")
            assert_mode = connection.exec_driver_sql("SHOW transaction_read_only").scalar() == "on"
        else:
            connection.exec_driver_sql("PRAGMA query_only=ON")
            connection.exec_driver_sql("BEGIN")
            assert_mode = connection.exec_driver_sql("PRAGMA query_only").scalar() == 1
        if not assert_mode:
            raise RuntimeError("Read-only enforcement unavailable")
        try:
            with Session(connection, autoflush=False) as db:
                yield db
        finally:
            connection.rollback()


def report(db):
    conn = db.connection()
    schema = inspect(conn)
    index = any(i["name"] == "ix_wam_history" and
                i["column_names"] == ["phone_number", "created_at", "id"]
                for i in schema.get_indexes(M.__tablename__))
    if index and conn.dialect.name == "postgresql":
        index = bool(db.scalar(text("SELECT indisvalid AND indisready FROM pg_index "
                                    "WHERE indexrelid=to_regclass('ix_wam_history')")))
    counts = db.query(func.count(M.id)).join(Chat, Chat.phone_number == M.phone_number).group_by(M.phone_number)
    sizes = [n for n, in counts]
    ambiguous, collisions = conflicts(db)
    total, oldest, newest, media = db.query(func.count(M.id), func.min(M.created_at),
                                            func.max(M.created_at), func.count(M.media_id)).one()
    types = ("audio", "image", "video", "document")
    files = dict(db.query(A.media_type, func.count(A.id)).group_by(A.media_type).all())
    revision = db.scalar(text("SELECT version_num FROM alembic_version")) if schema.has_table("alembic_version") else None
    return dict(total_conversations=db.query(Chat).count(), total_messages=total,
                **{f"conversations_over_{limit}": sum(n > limit for n in sizes) for limit in (100, 500, 1000)},
                largest_conversation=max(sizes, default=0), oldest_utc=oldest, newest_utc=newest,
                pagination_index_ready=index, normalization_ambiguities=len(ambiguous),
                customer_identity_conflicts=len(collisions), messages_with_media_id=media,
                unmatched_messages=total - sum(sizes),
                attachment_metadata={kind: files.get(kind, 0) for kind in types},
                other_attachment_count=sum(v for k, v in files.items() if k not in types),
                flags={name: getattr(settings, name) for name in type(settings).model_fields
                       if name.startswith(("WHATSAPP_HISTORY_", "WHATSAPP_MEDIA_ARCHIVE_"))
                       and name.endswith("_ENABLED")},
                migration_revision=revision, database_writes=0, external_api_requests=0)


def run(bind):
    if bind.dialect.name == "sqlite" and not Path(bind.url.database or "").is_file():
        raise RuntimeError("Existing database required")
    with bind.connect() as conn:
        try:
            with readonly(conn) as db:
                return report(db)
        finally:
            if bind.dialect.name == "sqlite":
                conn.invalidate()  # Discard the query-only connection.


if __name__ == "__main__":
    try:
        print(json.dumps(run(engine), default=str, indent=2))
    except Exception:
        sys.exit("History diagnostic failed. Check database access, schema and read-only support.")
