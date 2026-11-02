"""Versioned, explicitly invoked schema upgrades. Back up the database first."""
from contextlib import contextmanager
from pathlib import Path
import threading

_memory_migration_lock = threading.Lock()
from sqlalchemy import inspect, text


@contextmanager
def migration_lock(engine):
    if engine.dialect.name == "mysql":
        with engine.connect() as connection:
            if connection.execute(text("SELECT GET_LOCK('agri_schema_migration', 60)")).scalar() != 1:
                raise RuntimeError("Another schema migration is running")
            try:
                yield
            finally:
                connection.execute(text("SELECT RELEASE_LOCK('agri_schema_migration')"))
    elif engine.url.database in (None, "", ":memory:"):
        with _memory_migration_lock:
            yield
    else:
        # OS lock serializes separate migration processes without locking their DDL connections.
        lock = open(str(Path(engine.url.database or "ai_assistant.db").resolve()) + ".migration.lock", "a+b")
        try:
            lock.write(b"0")
            lock.flush()
            lock.seek(0)
            if __import__("os").name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield
        finally:
            lock.close()


def upgrade():
    from app import database
    from app.models import db_models  # registers metadata
    engine = database.engine
    with migration_lock(engine):
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(64) PRIMARY KEY)"))
        with engine.connect() as connection:
            applied = set(connection.execute(text("SELECT version FROM schema_migrations")).scalars())
        if "001_legacy" not in applied:
            database._upgrade_legacy_schema()
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('001_legacy')"))
        if "002_integrity" not in applied:
            db_models.FileCleanup.__table__.create(engine, checkfirst=True)
            columns = {c["name"] for c in inspect(engine).get_columns("diagnosis")}
            with engine.begin() as connection:
                for name, kind in {"task_token": "VARCHAR(36)", "task_started_at": "DATETIME"}.items():
                    if name not in columns:
                        connection.execute(text(f"ALTER TABLE diagnosis ADD COLUMN {name} {kind}"))
            # Never silently discard conflicting historical rows.
            for table, name, fields in (
                ("favorites", "uq_favorite_item", "user_id, item_type, item_id"),
                ("knowledge_versions", "uq_knowledge_version", "knowledge_id, version"),
            ):
                inspector = inspect(engine)
                existing = {i["name"] for i in inspector.get_indexes(table)} | {i["name"] for i in inspector.get_unique_constraints(table)}
                if name in existing:
                    continue
                with engine.begin() as connection:
                    nonnull = " AND ".join(f"{f.strip()} IS NOT NULL" for f in fields.split(","))
                    duplicates = connection.execute(text(f"SELECT 1 FROM {table} WHERE {nonnull} GROUP BY {fields} HAVING COUNT(*) > 1 LIMIT 1")).first()
                    if duplicates:
                        raise RuntimeError(f"Resolve duplicate rows in {table} before retrying migration; no rows were deleted")
                    connection.execute(text(f"CREATE UNIQUE INDEX {name} ON {table} ({fields})"))
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('002_integrity')"))

        if "003_query_indexes" not in applied:
            for table in (db_models.ChatSession.__table__, db_models.Message.__table__, db_models.Favorite.__table__):
                for index in table.indexes:
                    if index.name in {"ix_sessions_user_updated", "ix_sessions_user_type_updated", "ix_messages_session_sequence", "ix_favorites_user_created", "ix_favorites_user_type_created"}:
                        index.create(engine, checkfirst=True)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('003_query_indexes')"))

        if "004_auth_state" not in applied:
            for model in (db_models.AuthBudget, db_models.SmsChallenge, db_models.RevokedToken):
                model.__table__.create(engine, checkfirst=True)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('004_auth_state')"))

        if "005_diagnosis_evidence" not in applied:
            columns = {c["name"] for c in inspect(engine).get_columns("diagnosis")}
            with engine.begin() as connection:
                for name, kind in {"conditions": "TEXT", "medications": "TEXT", "questions": "JSON",
                                   "round": "INTEGER DEFAULT 1", "version": "INTEGER NOT NULL DEFAULT 1"}.items():
                    if name not in columns:
                        connection.execute(text(f"ALTER TABLE diagnosis ADD COLUMN {name} {kind}"))
                connection.execute(text("UPDATE case_records SET review_key = source_diagnosis_id WHERE review_key IS NULL AND source_diagnosis_id IS NOT NULL"))
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('005_diagnosis_evidence')"))

        if "005_chat_turns" not in applied:
            columns = {c["name"] for c in inspect(engine).get_columns("chat_sessions")}
            with engine.begin() as connection:
                for name, kind in {"generation_token": "VARCHAR(36)", "generation_started_at": "DATETIME"}.items():
                    if name not in columns:
                        connection.execute(text(f"ALTER TABLE chat_sessions ADD COLUMN {name} {kind}"))
            # Legacy messages had nullable sequence values; normalize them before cursor pagination.
            with engine.begin() as connection:
                legacy = connection.execute(text("SELECT DISTINCT session_id FROM messages WHERE sequence IS NULL")).scalars().all()
                for session_id in legacy:
                    rows = connection.execute(text("SELECT id FROM messages WHERE session_id=:sid ORDER BY COALESCE(sequence, 0), created_at, id"), {"sid": session_id}).scalars().all()
                    for number, message_id in enumerate(rows, 1):
                        connection.execute(text("UPDATE messages SET sequence=:seq WHERE id=:id"), {"seq": number, "id": message_id})
                    connection.execute(text("UPDATE chat_sessions SET next_message_seq=:seq WHERE id=:sid"), {"seq": len(rows), "sid": session_id})
            db_models.ChatTurn.__table__.create(engine, checkfirst=True)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('005_chat_turns')"))

        if "006_registration_invitations" not in applied:
            db_models.RegistrationInvitation.__table__.create(engine, checkfirst=True)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('006_registration_invitations')"))

        if "007_feedback_audit" not in applied:
            # B7-6：反馈乐观锁版本号 + 处理审计历史。
            columns = {c["name"] for c in inspect(engine).get_columns("feedback")}
            with engine.begin() as connection:
                for name, kind in {"version": "INTEGER NOT NULL DEFAULT 1",
                                   "metadata": "JSON"}.items():
                    if name not in columns:
                        connection.execute(text(f"ALTER TABLE feedback ADD COLUMN {name} {kind}"))
                # 历史行补齐版本号，保证乐观锁可比较。
                connection.execute(text("UPDATE feedback SET version = 1 WHERE version IS NULL"))
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('007_feedback_audit')"))


        if '008_continuous_learning' not in applied:
            db_models.LearningSample.__table__.create(engine, checkfirst=True)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO schema_migrations(version) VALUES ('008_continuous_learning')"))


if __name__ == "__main__":
    upgrade()
