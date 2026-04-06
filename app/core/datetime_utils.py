"""UTC datetime helpers for DB compatibility with asyncpg (avoid naive/aware mix).

When comparing a value read from PostgreSQL/asyncpg with ``utc_now()``, always normalize
the stored value first (``to_utc_aware``) or use ``is_before_utc_now`` / ``is_after_utc_now``.
Mixing naive and aware datetimes in Python raises ``TypeError``.
"""
import datetime as dt


def utc_now() -> dt.datetime:
    """Return current time as timezone-aware UTC (for comparisons and to_utc_naive)."""
    return dt.datetime.now(dt.timezone.utc)


def to_utc_aware(d: dt.datetime | None) -> dt.datetime | None:
    """Ensure datetime is timezone-aware UTC; if naive, assume UTC. Returns None if d is None."""
    if d is None:
        return None
    if d.tzinfo is None:
        return d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def to_utc_naive(d: dt.datetime | None) -> dt.datetime | None:
    """
    Convert to naive UTC for PostgreSQL TIMESTAMP columns.
    asyncpg can mix naive and aware; using consistent naive UTC avoids the error.
    """
    if d is None:
        return None
    if d.tzinfo is None:
        return d
    return d.astimezone(dt.timezone.utc).replace(tzinfo=None)


def is_before_utc_now(stored: dt.datetime | None) -> bool:
    """True if ``stored`` is strictly before current UTC. ``None`` → False."""
    if stored is None:
        return False
    return to_utc_aware(stored) < utc_now()


def is_after_utc_now(stored: dt.datetime | None) -> bool:
    """True if ``stored`` is strictly after current UTC. ``None`` → False."""
    if stored is None:
        return False
    return to_utc_aware(stored) > utc_now()
