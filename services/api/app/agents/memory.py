"""Conversation memory storage.

Postgres (dev compose and production): threads survive restarts and are shared by
every worker and replica. Anything else (SQLite in tests): in-process memory.
"""

from functools import lru_cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import make_url

from app.core.config import get_settings


@lru_cache
def get_checkpointer() -> BaseCheckpointSaver:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "postgresql":
        return MemorySaver()

    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        url.set(drivername="postgresql").render_as_string(hide_password=False),
        min_size=1,
        max_size=10,
        open=True,
        check=ConnectionPool.check_connection,  # survive a database restart
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    saver = PostgresSaver(pool)
    saver.setup()  # creates its tables; the caller holds the startup lock
    return saver
