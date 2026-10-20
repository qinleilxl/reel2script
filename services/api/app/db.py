from functools import lru_cache
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import settings


@lru_cache
def engine():
    url = settings().database_url
    return create_engine(
        url, pool_pre_ping=True, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {}
    )


def session_factory():
    return sessionmaker(engine(), expire_on_commit=False)
