import logging
import ssl
from datetime import UTC

import pytest

from sched_services import utc_now
from sched_services.database import DatabaseManager
from sched_services.observability.logging import JsonFormatter, TraceIdFilter
from sched_services.redis import RedisManager

pytestmark = pytest.mark.unit


def test_utc_now_is_aware():
    assert utc_now().tzinfo is UTC


def test_trace_id_filter_and_formatter_keep_explicit_trace_id():
    record = logging.LogRecord("t", logging.INFO, "f", 1, "m", (), None)
    record.trace_id = "explicit"
    assert TraceIdFilter().filter(record) is True
    assert record.trace_id == "explicit"
    assert '"trace_id": "explicit"' in JsonFormatter().format(record)


async def test_database_manager_accepts_ssl_context():
    ctx = ssl.create_default_context()
    manager = DatabaseManager("postgresql+asyncpg://u:p@127.0.0.1:1/db", ssl_context=ctx, use_null_pool=True)
    await manager.aclose()


async def test_redis_manager_accepts_tls_files():
    manager = RedisManager("rediss://127.0.0.1:1/0", ssl_ca_certs="/certs/ca.crt", ssl_certfile="/c", ssl_keyfile="/k")
    await manager.aclose()
