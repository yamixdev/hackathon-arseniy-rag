"""Common durable lifecycle vocabulary for background operations."""

from datetime import UTC, datetime
from enum import StrEnum


class JobState(StrEnum):
    """Stable internal states mapped to each existing public API."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRYING = "retrying"


def timestamp() -> str:
    """Return a sortable UTC timestamp without process-local timezone assumptions."""
    return datetime.now(UTC).isoformat()
