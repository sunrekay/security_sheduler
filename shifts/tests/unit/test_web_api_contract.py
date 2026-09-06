"""Сторож контракта веб-клиента: каждый путь из web/src совпадает с маршрутом API.

Расхождение ловится здесь, а не на стенде: клиент и сервер пишутся раздельно, типы не связаны,
поэтому переименованный маршрут раньше давал 404 только в браузере (страницы «Настройки» и «График»).
Путь обязан стоять строкой прямо в вызове `api.*`: переменную сторож прочитать не может, а именно так
страница «Настройки» и унесла неверный путь мимо проверки.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from src.app import create_app
from src.constants import API_PREFIX

CALL = re.compile(r"""api\.(get|post|put|patch|del)\s*(?:<[^()]*?>)?\(\s*([`"])([^`"]*)\2""")
INDIRECT = re.compile(r"""api\.(?:get|post|put|patch|del)\s*(?:<[^()]*?>)?\(\s*(?![`"'])""")
PARAM = re.compile(r"\$\{[^{}]*\}")
PLACEHOLDER = re.compile(r"\{[^{}]*\}")
METHOD = {"del": "DELETE"}
SEGMENT = "1"  # подстановка вместо параметра: один сегмент пути


def _web_src() -> Path:
    """Исходники клиента: переменная окружения, монтирование в контейнере тестов или соседний каталог."""
    for path in [Path(p) for p in (os.environ.get("WEB_SRC"), "/web/src") if p] + [
        Path(__file__).resolve().parents[3] / "web" / "src"
    ]:
        if path.is_dir():
            return path
    pytest.skip("исходники web недоступны — сторож контракта работает в контейнере тестов")


def _sources(root: Path) -> list[tuple[str, str]]:
    """Пары «имя файла, текст» из исходников клиента; фикстуры превью в API не ходят."""
    return [(f.name, f.read_text(encoding="utf-8")) for f in sorted(root.rglob("*.ts*")) if "/dev/" not in f.as_posix()]


def _shape(path: str) -> str:
    """Путь без параметров и строки запроса: `/seats/${id}/confirm?x=1` → `/seats/{}/confirm`."""
    return PARAM.sub("{}", path).split("?")[0]


def _pattern(route_path: str) -> re.Pattern[str]:
    """Шаблон маршрута как регулярное выражение: `/seats/{seat_id}` → `/seats/[^/]+`."""
    return re.compile("[^/]+".join(re.escape(part) for part in PLACEHOLDER.split(route_path)))


def _add(found: dict[str, set[str]], key: str, name: str) -> None:
    found.setdefault(key, set()).add(name)


def test_every_web_path_matches_a_route() -> None:
    schema = create_app().openapi()["paths"]
    routes = {path.removeprefix(API_PREFIX): [m.upper() for m in operations] for path, operations in schema.items()}
    patterns: dict[str, list[re.Pattern[str]]] = {}
    for route, methods in routes.items():
        for method in methods:
            patterns.setdefault(method, []).append(_pattern(route))
    calls: dict[str, set[str]] = {}
    hidden: set[str] = set()
    for name, text in _sources(_web_src()):
        for verb, _quote, path in CALL.findall(text):
            if path.startswith("/"):
                _add(calls, f"{METHOD.get(verb, verb.upper())} {_shape(path)}", name)
        if INDIRECT.search(text):
            hidden.add(name)
    assert calls, "не найдено ни одного вызова api.* — сторож потерял исходники клиента"
    assert not hidden, "путь API собран из переменной и не проверяется — поставьте строку прямо в вызов: " + ", ".join(
        sorted(hidden)
    )

    def fits(path: str, checks: list[re.Pattern[str]]) -> bool:
        return any(p.fullmatch(path.replace("{}", SEGMENT)) for p in checks)

    missing = sorted(
        f"{call} ({', '.join(sorted(files))})"
        for call, files in calls.items()
        if not fits(call.split(" ", 1)[1], patterns.get(call.split(" ", 1)[0], []))
    )
    assert not missing, "клиент зовёт несуществующие маршруты:\n" + "\n".join(missing)
