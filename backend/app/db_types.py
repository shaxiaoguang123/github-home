"""UTC instants at the ORM boundary, including SQLite's offset-less DATETIME."""

from datetime import UTC, datetime

from sqlalchemy import DateTime
from sqlalchemy.types import TypeDecorator


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        # Existing SQLite rows are UTC wall times, not server-local times.
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Persist the same instant in UTC and restore an explicit UTC offset.

    The underlying SQL type remains DATETIME on SQLite, so existing databases
    and backup schema checks remain compatible without rewriting stored rows.
    """

    impl = DateTime
    cache_ok = True

    def __init__(self):
        super().__init__(timezone=True)

    def process_bind_param(self, value, dialect):
        return as_utc(value)

    def process_result_value(self, value, dialect):
        return as_utc(value)
