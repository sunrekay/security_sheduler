import asyncio
import json
import logging

import pytest
from prometheus_client import CollectorRegistry

from sched_services.observability import (
    EVENT_LOOP_LAG_SPEC,
    EventLoopLagMonitor,
    MetricKind,
    MetricSpec,
    NoopMetrics,
    PrometheusMetrics,
    configure_logging,
    log_fields,
    new_trace_id,
    trace_id_ctx,
)
from sched_services.observability.logging import JsonFormatter

pytestmark = pytest.mark.unit


def test_log_fields_carries_trace_id():
    token = trace_id_ctx.set("abc")
    try:
        assert log_fields(event="x") == {"trace_id": "abc", "event": "x"}
    finally:
        trace_id_ctx.reset(token)
    assert len(new_trace_id()) == 32


def test_json_formatter_includes_extra_and_exception():
    record = logging.LogRecord("t", logging.ERROR, "f", 1, "hello %s", ("world",), None)
    record.event = "seat.assigned"
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record.exc_info = sys.exc_info()
    payload = json.loads(JsonFormatter().format(record))
    assert payload["msg"] == "hello world"
    assert payload["event"] == "seat.assigned"
    assert payload["trace_id"] == "-"
    assert "ValueError" in payload["exc"]


def test_configure_logging_is_idempotent(capsys):
    configure_logging("INFO", "json")
    configure_logging("DEBUG", "text")
    root = logging.getLogger()
    assert len(root.handlers) == 1
    logging.getLogger("t").info("ping")
    assert "ping" in capsys.readouterr().err


def test_noop_metrics_accept_everything():
    m = NoopMetrics()
    m.inc("a")
    m.observe("a", 1.0, {"x": "y"})
    m.set("a", 2.0)


def test_prometheus_metrics_record_and_reuse_collectors():
    registry = CollectorRegistry()
    specs = [
        MetricSpec("t_requests_total", MetricKind.COUNTER, "req", ("route",)),
        MetricSpec("t_duration_seconds", MetricKind.HISTOGRAM, "dur", (), buckets=(0.1, 1.0)),
        MetricSpec("t_gauge", MetricKind.GAUGE, "g"),
    ]
    first = PrometheusMetrics(specs, registry=registry)
    first.inc("t_requests_total", {"route": "/x"}, 2)
    first.observe("t_duration_seconds", 0.5)
    first.set("t_gauge", 7)
    second = PrometheusMetrics(specs, registry=registry)  # идемпотентность build()
    second.inc("t_requests_total", {"route": "/x"})
    assert registry.get_sample_value("t_requests_total", {"route": "/x"}) == 3.0
    assert registry.get_sample_value("t_gauge") == 7.0
    with pytest.raises(ValueError, match="не объявлена"):
        first.inc("unknown")


async def test_event_loop_lag_monitor_measures_and_closes():
    registry = CollectorRegistry()
    metrics = PrometheusMetrics([EVENT_LOOP_LAG_SPEC], registry=registry)
    monitor = EventLoopLagMonitor(metrics, interval_seconds=0.01)
    lag = await monitor.measure_once()
    assert lag >= 0.0
    monitor.start()
    monitor.start()
    await asyncio.sleep(0.03)
    await monitor.aclose()
    await monitor.aclose()
    assert registry.get_sample_value("sched_event_loop_lag_seconds_count") >= 1


def test_prometheus_metrics_exposes_its_registry():
    from prometheus_client import CollectorRegistry

    from sched_services.observability import MetricSpec, PrometheusMetrics

    registry = CollectorRegistry()
    metrics = PrometheusMetrics([MetricSpec("lib_test_total", "counter", "тест", ())], registry=registry)
    assert metrics.registry is registry  # сервис отдаёт /metrics из этого реестра, не из глобального
