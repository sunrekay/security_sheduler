"""Политика пароля повторяет realm: отказ — доменный, до обращения в Keycloak."""

import pytest

from src.exceptions import DomainValidationError
from src.services.common import new_password, validate_password

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("password", ["Guard2026", "ohrana-01", "пост1деньночь", "a1234567", "x" * 63 + "1"])
def test_valid_passwords(password: str):
    assert validate_password(password) == password


@pytest.mark.parametrize(
    "password",
    ["short1", "x" * 65, "NoDigitsHere", "12345678", "UPPER123", "with space1", "", " " * 8, "\t\t\t\t\t\t\t1a"],
)
def test_invalid_passwords(password: str):
    with pytest.raises(DomainValidationError):
        validate_password(password)


def test_generated_password_passes_policy():
    for _ in range(50):
        assert validate_password(new_password())
