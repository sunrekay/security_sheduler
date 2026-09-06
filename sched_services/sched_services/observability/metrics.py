"""Метрики за recorder-протоколом: Noop по умолчанию, Prometheus opt-in. Лейблы — только закрытые множества."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol


class MetricKind(StrEnum):
    """Тип коллектора."""

    COUNTER = "counter"
    HISTOGRAM = "histogram"
    GAUGE = "gauge"


@dataclass(frozen=True)
class MetricSpec:
    """Объявление метрики: имя по стандарту `<svc>_<subsystem>_<name>_<unit>`, лейблы — закрытые множества."""

    name: str
    kind: MetricKind
    help: str
    labels: tuple[str, ...] = ()
    buckets: tuple[float, ...] | None = None


class MetricsRecorder(Protocol):
    """Контракт записи метрик; реализации — NoopMetrics и PrometheusMetrics."""

    def inc(self, name: str, labels: Mapping[str, str] | None = None, value: float = 1.0) -> None: ...

    def observe(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None: ...

    def set(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None: ...


class NoopMetrics:
    """Метрики выключены: поведение слоя байт-в-байт прежнее."""

    def inc(self, name: str, labels: Mapping[str, str] | None = None, value: float = 1.0) -> None:
        return None

    def observe(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        return None

    def set(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        return None


_COLLECTORS: dict[tuple[int, str], Any] = {}


class PrometheusMetrics:
    """Prometheus-коллекторы по спецификациям; повторный build() в процессе переиспользует коллекторы."""

    def __init__(self, specs: Iterable[MetricSpec], *, registry: Any | None = None) -> None:
        try:
            from prometheus_client import REGISTRY, Counter, Gauge, Histogram
        except ImportError as exc:  # pragma: no cover  # зависимость объявлена; ветка защищает установку без extras
            raise ImportError("prometheus_client не установлен, метрики Prometheus недоступны") from exc
        self._registry = registry if registry is not None else REGISTRY
        factories: dict[MetricKind, Any] = {
            MetricKind.COUNTER: Counter,
            MetricKind.HISTOGRAM: Histogram,
            MetricKind.GAUGE: Gauge,
        }
        self._collectors: dict[str, Any] = {}
        for spec in specs:
            key = (id(self._registry), spec.name)
            collector = _COLLECTORS.get(key)
            if collector is None:
                kwargs: dict[str, Any] = {"registry": self._registry}
                if spec.kind is MetricKind.HISTOGRAM and spec.buckets:
                    kwargs["buckets"] = spec.buckets
                collector = factories[spec.kind](spec.name, spec.help, list(spec.labels), **kwargs)
                _COLLECTORS[key] = collector
            self._collectors[spec.name] = collector

    @property
    def registry(self) -> Any:
        return self._registry

    def _resolve(self, name: str, labels: Mapping[str, str] | None) -> Any:
        try:
            collector = self._collectors[name]
        except KeyError as exc:
            raise ValueError(f"метрика {name!r} не объявлена в спецификациях") from exc
        return collector.labels(**labels) if labels else collector

    def inc(self, name: str, labels: Mapping[str, str] | None = None, value: float = 1.0) -> None:
        self._resolve(name, labels).inc(value)

    def observe(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        self._resolve(name, labels).observe(value)

    def set(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        self._resolve(name, labels).set(value)
