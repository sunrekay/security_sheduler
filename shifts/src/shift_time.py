from datetime import datetime


def prorated_paid_minutes(
    starts_at: datetime, ends_at: datetime, paid_minutes: int, effective_from: datetime | None
) -> int:
    """Оплата остатка пропорциональна его доле в смене. Неполные минуты отбрасываем."""
    start = max(starts_at, effective_from or starts_at)
    remaining = max(0.0, (ends_at - start).total_seconds())
    return int(paid_minutes * remaining / (ends_at - starts_at).total_seconds())
