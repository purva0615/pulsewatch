"""Pure, deterministic incident transitions. Persist atomically in a later package."""
from dataclasses import dataclass, replace
from enum import Enum

class Outcome(str, Enum):
    SUCCESS = 'success'
    FAILURE = 'failure'
    UNKNOWN = 'unknown'  # scheduler/worker error, not evidence of target failure

class Status(str, Enum):
    UNKNOWN = 'unknown'
    UP = 'up'
    DEGRADED = 'degraded'
    DOWN = 'down'
    RECOVERING = 'recovering'

class Event(str, Enum):
    OPEN = 'incident.opened'
    CLOSE = 'incident.resolved'

@dataclass(frozen=True)
class Policy:
    failures: int = 2
    successes: int = 2
    def __post_init__(self):
        if not 1 <= self.failures <= 10 or not 1 <= self.successes <= 10:
            raise ValueError('thresholds must be in 1..10')

@dataclass(frozen=True)
class State:
    status: Status = Status.UNKNOWN
    failures: int = 0
    successes: int = 0
    incident_open: bool = False
    last_slot: int = -1

@dataclass(frozen=True)
class Transition:
    state: State
    event: Event | None = None
    accepted: bool = True

def apply(state: State, slot: int, outcome: Outcome, policy: Policy = Policy(), *, interval_slots: int = 1) -> Transition:
    """slot is an integer UTC schedule index; retry attempts are not separate slots.

    Duplicate/stale results are ignored. Missing slots break consecutive streaks,
    but never close an incident. Call under a per-monitor DB row lock in production.
    """
    if slot < 0 or interval_slots < 1 or not isinstance(outcome, Outcome):
        raise ValueError('invalid observation')
    if slot <= state.last_slot:
        return Transition(state, accepted=False)
    gap = state.last_slot >= 0 and slot != state.last_slot + interval_slots
    s = replace(state, last_slot=slot, failures=0 if gap else state.failures,
                successes=0 if gap else state.successes)
    if outcome is Outcome.UNKNOWN:
        return Transition(replace(s, failures=0, successes=0, status=Status.UNKNOWN))
    if outcome is Outcome.FAILURE:
        n = min(s.failures + 1, policy.failures)
        if s.incident_open:
            return Transition(replace(s, failures=n, successes=0, status=Status.DOWN))
        if n >= policy.failures:
            return Transition(replace(s, failures=n, successes=0, incident_open=True, status=Status.DOWN), Event.OPEN)
        return Transition(replace(s, failures=n, successes=0, status=Status.DEGRADED))
    n = min(s.successes + 1, policy.successes)
    if s.incident_open and n < policy.successes:
        return Transition(replace(s, failures=0, successes=n, status=Status.RECOVERING))
    return Transition(replace(s, failures=0, successes=n, incident_open=False, status=Status.UP),
                      Event.CLOSE if s.incident_open else None)
