"""One PostgreSQL transaction per request, shared by authentication and the handler."""

import os
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Connection, Engine, create_engine, make_url


def configured_engine() -> Engine:
    url = make_url(os.environ["ZHIXU_DATABASE_URL"])
    if url.drivername != "postgresql+psycopg" or not url.database:
        raise ValueError("ZHIXU_DATABASE_URL 需要 postgresql+psycopg 和明确的数据库名")
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


def get_db(request: Request) -> Iterator[Connection]:
    with request.app.state.engine.begin() as db:
        yield db
