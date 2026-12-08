"""数据库与 Redis 连接（SQLAlchemy 2.0 同步会话 + redis 客户端）。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

engine = create_engine(settings.db_url, pool_pre_ping=True, pool_size=10, max_overflow=20)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


import redis  # noqa: E402  (避免在 engine 构建前加载)

redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
