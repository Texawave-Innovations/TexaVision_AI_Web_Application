"""Per-seat vacancy state machine (pure logic: no I/O, no wall clock, no database).

Time is an injected float (seconds, any monotonic origin), so every rule is unit-testable exactly.

Rules (critical):
  * EMPTY only ever starts a *candidate*. A vacancy is confirmed only after `confirm_seconds` of continuous EMPTY
    evidence (>= `min_observations` valid observations, no gap longer than `pending_grace_seconds`).
  * OCCUPIED/PERSON evidence cancels a candidate immediately (fail-safe: no false vacancy alerts).
  * UNKNOWN (uncertain / low confidence / no box) is NEVER evidence of vacancy; it neither confirms nor
    (briefly) cancels, and after the grace period the candidate is discarded.
  * Camera loss / stale data discards candidates and makes the seat UNKNOWN. A confirmed vacancy is closed at the
    last valid observation after `lost_close_seconds` of blindness, so blind time is not counted for long.
  * One open vacancy per seat by construction; a quick return-and-vacate within `merge_window_seconds` re-opens the
    previous event (REOPEN) instead of creating a new one (no duplicate events / notifications).
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field

from .matcher import Obs


class St(str, enum.Enum):
    UNKNOWN = "unknown"
    OCCUPIED = "occupied"
    PENDING = "pending"   # candidate vacancy, not yet confirmed (no event, no timer)
    VACANT = "vacant"     # confirmed vacancy, event open


@dataclass(frozen=True)
class Policy:
    confirm_seconds: float = 5.0
    min_observations: int = 3
    pending_grace_seconds: float = 2.0   # tolerated gap/uncertainty inside the 5 s window
    return_debounce_seconds: float = 2.0  # OCCUPIED must persist this long to close a vacancy
    merge_window_seconds: float = 10.0
    stale_seconds: float = 3.0            # no valid observation for this long => seat is UNKNOWN
    lost_close_seconds: float = 30.0      # blind this long => close the open vacancy at last valid observation

    def __post_init__(self) -> None:
        if self.confirm_seconds <= 0 or self.min_observations < 1:
            raise ValueError("confirm_seconds must be > 0 and min_observations >= 1")
        if self.pending_grace_seconds > self.stale_seconds:
            raise ValueError("pending_grace_seconds must be <= stale_seconds")


@dataclass(frozen=True)
class Action:
    kind: str                    # status | open | reopen | close
    t: float
    status: str | None = None    # for kind == status: occupied | empty | unknown
    conf: float | None = None
    started_t: float | None = None    # open/reopen/close: first EMPTY observation of the run
    confirmed_t: float | None = None  # open/reopen/close: when the 5 s verification completed
    ended_t: float | None = None      # close
    reason: str | None = None         # close: returned | observation_lost


@dataclass
class SeatMachine:
    policy: Policy = field(default_factory=Policy)
    state: St = St.UNKNOWN
    reported: str = "unknown"
    # candidate / event bookkeeping
    t0: float | None = None
    n_obs: int = 0
    last_empty_t: float | None = None
    last_valid_t: float | None = None
    occ_since: float | None = None
    blind: bool = False
    base: str = "unknown"                # status shown while PENDING (the status before the candidate)
    started_t: float | None = None       # of the OPEN event
    confirmed_t: float | None = None
    closed_t: float | None = None        # start of the occupied run that closed the last event (merge window)

    # ------------------------------------------------------------------ public API
    @property
    def status(self) -> str:
        if self.state is St.VACANT:
            return "unknown" if self.blind else "empty"
        if self.state is St.PENDING:
            return self.base
        return self.state.value

    @property
    def has_open_event(self) -> bool:
        return self.state is St.VACANT

    def observe(self, t: float, obs: Obs, conf: float | None = None) -> list[Action]:
        acts: list[Action] = []
        self._expire(t, acts)
        if obs is Obs.EMPTY:
            self._on_empty(t, conf, acts)
        elif obs is Obs.OCCUPIED:
            self._on_occupied(t, conf, acts)
        # Obs.UNKNOWN: no evidence either way; _expire already applied the time-based consequences
        self._sync(t, conf, acts)
        return acts

    def tick(self, t: float) -> list[Action]:
        """Call periodically (e.g. 1 Hz) so silence (no frames at all) is handled even with no observations."""
        acts: list[Action] = []
        self._expire(t, acts)
        self._sync(t, None, acts)
        return acts

    def camera_lost(self, t: float) -> list[Action]:
        """The camera is not delivering video. Never interpreted as EMPTY."""
        acts: list[Action] = []
        self._expire(t, acts)
        if self.state is St.PENDING:
            self._discard()
        if self.state is St.OCCUPIED:
            self.state = St.UNKNOWN
        if self.state is St.VACANT:
            self.blind = True
            self.occ_since = None
        self._sync(t, None, acts)
        return acts

    def resume_open(self, t: float, started_t: float, confirmed_t: float) -> None:
        """Restart recovery: an open vacancy exists in the database. Resume it as 'blind' until fresh evidence."""
        self.state = St.VACANT
        self.blind = True
        self.started_t, self.confirmed_t = started_t, confirmed_t
        self.last_valid_t = t       # the lost_close timer starts now
        self.reported = "unknown"
        self.base = "unknown"

    # ------------------------------------------------------------------ internals
    def _discard(self) -> None:
        self.state = St.OCCUPIED if self.base == "occupied" else St.UNKNOWN
        self.t0 = self.last_empty_t = None
        self.n_obs = 0

    def _expire(self, t: float, acts: list[Action]) -> None:
        p = self.policy
        if self.state is St.PENDING and self.last_empty_t is not None and t - self.last_empty_t > p.pending_grace_seconds:
            self._discard()
        lv = self.last_valid_t
        if lv is None:
            return
        gap = t - lv
        if self.state is St.OCCUPIED and gap > p.stale_seconds:
            self.state = St.UNKNOWN
        elif self.state is St.VACANT:
            if self.occ_since is not None and gap > p.pending_grace_seconds:
                self.occ_since = None            # return run interrupted by silence/uncertainty
            if gap > p.stale_seconds:
                self.blind = True
            if gap > p.lost_close_seconds:
                acts.append(Action("close", t, started_t=self.started_t, confirmed_t=self.confirmed_t,
                                   ended_t=lv, reason="observation_lost"))
                self._after_close(lv)
                self.state = St.UNKNOWN

    def _after_close(self, ended_t: float) -> None:
        self.closed_t = ended_t
        self.started_t = self.confirmed_t = None
        self.occ_since = None
        self.blind = False
        self.t0 = self.last_empty_t = None
        self.n_obs = 0

    def _on_empty(self, t: float, conf: float | None, acts: list[Action]) -> None:
        p = self.policy
        self.last_valid_t = t
        if self.state in (St.UNKNOWN, St.OCCUPIED):
            self.base = "occupied" if self.state is St.OCCUPIED else "unknown"
            self.state, self.t0, self.n_obs, self.last_empty_t = St.PENDING, t, 1, t
            return
        if self.state is St.PENDING:
            self.n_obs += 1
            self.last_empty_t = t
            if t - self.t0 >= p.confirm_seconds and self.n_obs >= p.min_observations:
                self.state = St.VACANT
                self.blind = False
                self.occ_since = None
                merged = self.closed_t is not None and (self.t0 - self.closed_t) <= p.merge_window_seconds
                self.started_t, self.confirmed_t = self.t0, t
                acts.append(Action("reopen" if merged else "open", t, started_t=self.t0, confirmed_t=t, conf=conf))
                self.t0 = None
            return
        # VACANT: empty evidence again -> any return run is void
        self.blind = False
        self.occ_since = None

    def _on_occupied(self, t: float, conf: float | None, acts: list[Action]) -> None:
        p = self.policy
        self.last_valid_t = t
        if self.state is St.PENDING:
            self._discard()
            self.state = St.OCCUPIED
        elif self.state is St.UNKNOWN:
            self.state = St.OCCUPIED
        elif self.state is St.VACANT:
            self.blind = False
            if self.occ_since is None:
                self.occ_since = t
            if t - self.occ_since >= p.return_debounce_seconds:
                acts.append(Action("close", t, started_t=self.started_t, confirmed_t=self.confirmed_t,
                                   ended_t=self.occ_since, reason="returned", conf=conf))
                self._after_close(self.occ_since)
                self.state = St.OCCUPIED

    def _sync(self, t: float, conf: float | None, acts: list[Action]) -> None:
        cur = self.status
        if cur != self.reported:
            self.reported = cur
            acts.append(Action("status", t, status=cur, conf=conf))
