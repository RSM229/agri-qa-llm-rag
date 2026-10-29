"""数据库连接；迁移只通过独立命令执行。

连接策略（重要）：
- ``USE_MYSQL=true`` 时以 MySQL 为唯一数据源。连不上会按配置重试；重试仍失败
  则**直接抛错退出，绝不静默回退到 SQLite**。原因：静默回退会让服务在一个陈旧
  的本地 sqlite 文件上跑起来，接口看起来正常、数据却与 MySQL 分叉，排查成本极高。
- ``USE_MYSQL=false`` 时才使用 SQLite（本地零依赖调试场景）。

另注：MySQL 官方镜像初始化时会先启动一个 ``--skip-networking`` 的临时实例，此时
docker healthcheck（``mysqladmin ping -h localhost`` 走 socket）已经通过，但 TCP
3306 尚未监听。仅依赖 ``depends_on: service_healthy`` 仍可能抢跑失败，因此这里必须
自带重试。
"""
import logging
import time

from sqlalchemy import create_engine, inspect, text, event, URL
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)


def _make_mysql_engine():
    url = URL.create("mysql+mysqlconnector", username=settings.MYSQL_USER,
                     password=settings.MYSQL_PASSWORD, host=settings.MYSQL_HOST,
                     port=settings.MYSQL_PORT, database=settings.MYSQL_DATABASE)
    return create_engine(url, pool_pre_ping=True, connect_args={"connection_timeout": 5})


def _connect_mysql_with_retry():
    """建立并试连 MySQL 引擎；全部重试失败返回 None。"""
    attempts = max(1, settings.MYSQL_CONNECT_RETRIES)
    delay = settings.MYSQL_CONNECT_RETRY_DELAY
    last_error = None

    for attempt in range(1, attempts + 1):
        try:
            candidate = _make_mysql_engine()
            with candidate.connect():
                pass
            if attempt > 1:
                logger.info("MySQL 连接成功（第 %s/%s 次尝试）", attempt, attempts)
            return candidate
        except Exception as exc:  # 驱动异常类型较多，统一捕获
            last_error = exc
            if attempt < attempts:
                logger.warning(
                    "连接 MySQL 失败（第 %s/%s 次）：%s；%.1fs 后重试",
                    attempt, attempts, exc, delay,
                )
                time.sleep(delay)

    logger.error("连接 MySQL 失败（已重试 %s 次）：%s", attempts, last_error)
    return None


if settings.USE_MYSQL:
    engine = _connect_mysql_with_retry()
    if engine is None:
        raise RuntimeError(
            "USE_MYSQL=true 但无法连接 MySQL "
            f"({settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{settings.MYSQL_DATABASE})，"
            f"已重试 {settings.MYSQL_CONNECT_RETRIES} 次。"
            "请确认数据库已就绪；若确实要使用 SQLite 本地库，请显式设置 USE_MYSQL=false。"
        )
    TEST_CONNECTION = True
else:
    engine = create_engine(
        "sqlite:///./ai_assistant.db", connect_args={"check_same_thread": False}
    )
    TEST_CONNECTION = False
    logger.warning(
        "USE_MYSQL=false：使用 SQLite 本地库 ai_assistant.db（仅限本地调试，数据与 MySQL 不共享）"
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def enable_sqlite_foreign_keys(connection, record):
    connection.execute("PRAGMA foreign_keys=ON")


if engine.dialect.name == "sqlite":
    event.listen(engine, "connect", enable_sqlite_foreign_keys)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _migrate_users_wechat_openid(inspector):
    """为用户表补充微信 openid 列。

    SQLite 不支持 ``ALTER TABLE ... ADD COLUMN ... UNIQUE``（报
    "Cannot add a UNIQUE column"），必须拆成「加普通列 + 建唯一索引」两步。
    """
    if "users" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("users")}
    if "wechat_openid" in columns:
        return

    with engine.begin() as connection:
        if engine.dialect.name == "mysql":
            connection.execute(
                text("ALTER TABLE users ADD COLUMN wechat_openid VARCHAR(100) UNIQUE")
            )
        else:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN wechat_openid VARCHAR(100)")
            )
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_wechat_openid "
                    "ON users (wechat_openid)"
                )
            )
    logger.info("已为 users 表补充 wechat_openid 列（%s）", engine.dialect.name)


def _upgrade_legacy_schema():
    Base.metadata.create_all(bind=engine)
    # create_all 不会为已有数据库补列；轻量迁移保证旧项目可直接升级。
    inspector = inspect(engine)

    if "feedback" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("feedback")}
        migrations = {
            "status": "ALTER TABLE feedback ADD COLUMN status VARCHAR(20) DEFAULT 'submitted'",
            "reply": "ALTER TABLE feedback ADD COLUMN reply TEXT",
            "updated_at": "ALTER TABLE feedback ADD COLUMN updated_at DATETIME",
        }
        with engine.begin() as connection:
            for name, statement in migrations.items():
                if name not in columns:
                    connection.execute(text(statement))

    _migrate_users_wechat_openid(inspector)
    additions = {
        "chat_sessions": {"next_message_seq": "INTEGER NOT NULL DEFAULT 0"},
        "messages": {"sequence": "INTEGER"},
        "diagnosis": {"ai_diagnosis": "TEXT"},
        "case_records": {"review_key": "VARCHAR(36)"},
    }
    with engine.begin() as connection:
        for table, fields in additions.items():
            if table not in inspector.get_table_names():
                continue
            columns = {column["name"] for column in inspector.get_columns(table)}
            for name, kind in fields.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{name}` {kind}"))
                    if name == "review_key":
                        connection.execute(text("CREATE UNIQUE INDEX ix_case_review_key ON case_records (review_key)"))
    if "users" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("users")}
        if "auth_version" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 0"))

    # 旧版本将 AI 诊断结果限制为 VARCHAR(200)，实际 Markdown 结果可能更长。
    # 迁移只针对已存在的 diagnosis 表，避免影响首次建库。
    if "diagnosis" in inspector.get_table_names() and engine.dialect.name == "mysql":
        final_type = next(column["type"] for column in inspector.get_columns("diagnosis")
                          if column["name"] == "final_diagnosis")
        if str(final_type).upper() != "TEXT":
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE diagnosis MODIFY COLUMN final_diagnosis TEXT"))


def init_db():
    """Explicit migration entrypoint; never called by application startup."""
    from app.migrations import upgrade
    upgrade()


if __name__ == "__main__":
    init_db()
