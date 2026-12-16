"""Pure UTC slot arithmetic, with no unbounded catch-up."""
from datetime import datetime, timezone

def due_slot(now: datetime, interval_seconds: int, *, offset_seconds: int = 0) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('timezone-aware datetime required')
    if interval_seconds < 60 or not 0 <= offset_seconds < interval_seconds:
        raise ValueError('invalid schedule')
    seconds = int(now.timestamp() // 1)
    slot = ((seconds - offset_seconds) // interval_seconds) * interval_seconds + offset_seconds
    return datetime.fromtimestamp(slot, timezone.utc)
