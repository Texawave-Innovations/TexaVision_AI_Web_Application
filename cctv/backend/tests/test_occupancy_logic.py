"""Phase 5 pure-logic tests: seat matcher + per-seat vacancy state machine with an injected clock."""
import pytest

from app.occupancy.matcher import MatchConfig, Obs, classify_seat
from app.occupancy.statemachine import Policy, SeatMachine, St

E, O, U = Obs.EMPTY, Obs.OCCUPIED, Obs.UNKNOWN
STEP = 0.25  # ~4 fps


def feed(m: SeatMachine, obs: Obs, t0: float, t1: float, step: float = STEP):
    """Feed `obs` at every `step` from t0 up to and including t1; return all actions."""
    out, t = [], t0
    while t <= t1 + 1e-9:
        out += m.observe(t, obs, 0.9 if obs is not U else None)
        t += step
    return out


def kinds(acts):
    return [a.kind for a in acts if a.kind != "status"]


# ------------------------------------------------------------------ matcher
ROI = (0.2, 0.2, 0.6, 0.8)


def box(name, conf, b):
    return {"name": name, "conf": conf, "box": list(b)}


def test_matcher_basic_classes():
    inside = (0.3, 0.3, 0.5, 0.7)
    assert classify_seat([box("EMPTY", 0.8, inside)], ROI)[0] is E
    assert classify_seat([box("OCCUPIED", 0.8, inside)], ROI)[0] is O
    assert classify_seat([box("PERSON", 0.8, inside)], ROI)[0] is O
    assert classify_seat([], ROI) == (U, None)


def test_matcher_uncertain_low_conf_and_outside_are_never_empty():
    inside, outside = (0.3, 0.3, 0.5, 0.7), (0.7, 0.1, 0.9, 0.3)
    assert classify_seat([box("UNCERTAIN", 0.99, inside)], ROI)[0] is U
    assert classify_seat([box("EMPTY", 0.3, inside)], ROI)[0] is U           # below min_conf_empty
    assert classify_seat([box("EMPTY", 0.99, outside)], ROI)[0] is U         # another seat's box
    assert classify_seat([box("SOMETHING_ELSE", 0.99, inside)], ROI)[0] is U  # unknown class: no assumption
    assert classify_seat([{"name": "EMPTY"}, None, {"box": "x"}], ROI)[0] is U  # malformed input ignored


def test_matcher_occupied_wins_over_empty_conflict():
    inside = (0.3, 0.3, 0.5, 0.7)
    obs, conf = classify_seat([box("EMPTY", 0.95, inside), box("PERSON", 0.4, inside)], ROI)
    assert obs is O and conf == 0.4


def test_matcher_iou_overlap_counts_when_center_outside():
    b = (0.45, 0.3, 0.95, 0.7)  # center (0.7, .5) outside the ROI, IoU ~0.16
    assert classify_seat([box("EMPTY", 0.9, b)], ROI, MatchConfig(min_iou=0.1))[0] is E
    assert classify_seat([box("EMPTY", 0.9, b)], ROI, MatchConfig(min_iou=0.9))[0] is U


# ------------------------------------------------------------------ 5-second verification
def test_vacancy_not_confirmed_before_5_seconds_then_confirmed_at_5():
    m = SeatMachine()
    acts = feed(m, E, 0.0, 4.75)
    assert kinds(acts) == [] and m.state is St.PENDING and m.status == "unknown"  # no EMPTY status before confirm
    acts = m.observe(5.0, E, 0.9)
    assert kinds(acts) == ["open"]
    a = [x for x in acts if x.kind == "open"][0]
    assert (a.started_t, a.confirmed_t) == (0.0, 5.0)
    assert m.status == "empty"


def test_exactly_one_open_event_for_a_long_vacancy():
    m = SeatMachine()
    acts = feed(m, E, 0.0, 600.0)
    assert kinds(acts).count("open") == 1 and "reopen" not in kinds(acts)


def test_occupied_cancels_candidate_and_restart_needs_full_5_seconds():
    m = SeatMachine()
    feed(m, O, 0.0, 1.0)
    feed(m, E, 1.25, 4.0)                     # 2.75 s of empty
    assert m.state is St.PENDING and m.status == "occupied"  # still shown as occupied while unconfirmed
    feed(m, O, 4.25, 4.5)
    assert m.state is St.OCCUPIED
    acts = feed(m, E, 4.75, 9.5)              # a NEW run: 4.75 s so far
    assert kinds(acts) == []
    assert kinds(m.observe(9.75, E, 0.9)) == ["open"]


def test_uncertain_never_confirms_vacancy():
    m = SeatMachine()
    m.observe(0.0, E, 0.9)
    acts = feed(m, U, 0.25, 30.0)
    assert kinds(acts) == [] and m.state is not St.VACANT and m.status != "empty"


def test_short_uncertain_gap_inside_grace_still_confirms_but_long_gap_restarts():
    m = SeatMachine()
    feed(m, E, 0.0, 2.0)
    feed(m, U, 2.25, 3.25)                    # 1.25 s uncertain (< 2 s grace)
    acts = feed(m, E, 3.5, 5.0)
    assert kinds(acts) == ["open"] and [a for a in acts if a.kind == "open"][0].started_t == 0.0

    m = SeatMachine()
    feed(m, E, 0.0, 2.0)
    feed(m, U, 2.25, 4.75)                    # 2.75 s uncertain (> grace) -> candidate discarded
    assert m.state is St.UNKNOWN
    acts = feed(m, E, 5.0, 9.75)
    assert kinds(acts) == []                  # restarted at 5.0, so 4.75 s so far
    assert kinds(m.observe(10.0, E, 0.9)) == ["open"]


def test_min_observations_prevents_two_sparse_frames_from_confirming():
    m = SeatMachine(policy=Policy(pending_grace_seconds=6.0, stale_seconds=10.0))
    m.observe(0.0, E, 0.9)
    assert kinds(m.observe(5.0, E, 0.9)) == []   # only 2 observations
    assert kinds(m.observe(5.25, E, 0.9)) == ["open"]


# ------------------------------------------------------------------ camera loss / missing frames
def test_camera_lost_during_candidate_discards_it_and_is_not_empty():
    m = SeatMachine()
    feed(m, E, 0.0, 3.0)
    m.camera_lost(3.25)
    assert m.state is St.UNKNOWN and m.status == "unknown"
    acts = feed(m, E, 10.0, 14.75)            # reconnect: must verify again from scratch
    assert kinds(acts) == []
    assert kinds(m.observe(15.0, E, 0.9)) == ["open"]


def test_silence_never_creates_a_vacancy_and_occupied_becomes_unknown():
    m = SeatMachine()
    feed(m, O, 0.0, 2.0)
    assert m.status == "occupied"
    acts = m.tick(10.0)
    assert m.status == "unknown" and kinds(acts) == []
    acts = m.tick(1000.0)
    assert kinds(acts) == [] and m.status == "unknown"


def test_silence_during_candidate_discards_it():
    m = SeatMachine()
    feed(m, E, 0.0, 4.0)
    m.tick(4.0 + 2.5)
    assert m.state is St.UNKNOWN
    assert kinds(m.observe(7.0, E, 0.9)) == []   # a single late EMPTY frame does not confirm anything


# ------------------------------------------------------------------ closing, debounce, merge, loss
def _vacant(m, until=5.0):
    feed(m, E, 0.0, until)
    assert m.state is St.VACANT


def test_return_closes_after_debounce_with_ended_at_first_occupied_frame():
    m = SeatMachine()
    _vacant(m)
    feed(m, E, 5.25, 20.0)
    acts = feed(m, O, 20.25, 22.25)
    close = [a for a in acts if a.kind == "close"]
    assert len(close) == 1
    c = close[0]
    assert c.reason == "returned" and c.ended_t == 20.25 and (c.started_t, c.confirmed_t) == (0.0, 5.0)
    assert m.status == "occupied" and not m.has_open_event


def test_brief_occupied_flicker_does_not_close_the_event():
    m = SeatMachine()
    _vacant(m)
    acts = feed(m, O, 10.0, 11.0)             # 1 s < 2 s debounce
    acts += feed(m, E, 11.25, 15.0)
    assert "close" not in kinds(acts) and m.state is St.VACANT


def test_quick_return_and_vacate_merges_into_previous_event():
    m = SeatMachine()
    _vacant(m)
    feed(m, O, 10.0, 12.25)                   # closed at ended_t=10.0
    acts = feed(m, E, 12.5, 17.5)             # empty again: gap since 10.0 is 2.5 s < 10 s merge window
    assert kinds(acts) == ["reopen"]


def test_late_vacate_creates_a_new_event():
    m = SeatMachine()
    _vacant(m)
    feed(m, O, 10.0, 12.25)
    acts = feed(m, E, 100.0, 105.0)
    assert kinds(acts) == ["open"]


def test_camera_outage_closes_vacancy_at_last_valid_observation_after_lost_close_window():
    m = SeatMachine()
    _vacant(m)
    feed(m, E, 5.25, 20.0)
    m.camera_lost(20.5)
    assert m.status == "unknown" and m.state is St.VACANT   # event stays open for short outages
    assert "close" not in kinds(m.tick(40.0))
    acts = m.tick(51.0)                                     # > 30 s blind
    c = [a for a in acts if a.kind == "close"]
    assert len(c) == 1 and c[0].reason == "observation_lost" and c[0].ended_t == 20.0
    assert m.state is St.UNKNOWN and not m.has_open_event


def test_short_outage_while_vacant_continues_the_same_event_without_duplicates():
    m = SeatMachine()
    _vacant(m)
    m.camera_lost(6.0)
    acts = feed(m, E, 12.0, 30.0)             # camera back after 6 s, seat still empty
    assert kinds(acts) == [] and m.status == "empty"


def test_resume_open_after_restart_does_not_duplicate_and_waits_for_evidence():
    m = SeatMachine()
    m.resume_open(100.0, started_t=0.0, confirmed_t=5.0)
    assert m.status == "unknown" and m.has_open_event
    acts = feed(m, E, 101.0, 130.0)
    assert kinds(acts) == [] and m.status == "empty"
    acts = feed(m, O, 131.0, 133.0)
    assert [a.reason for a in acts if a.kind == "close"] == ["returned"]


def test_policy_validation():
    with pytest.raises(ValueError):
        Policy(confirm_seconds=0)
    with pytest.raises(ValueError):
        Policy(pending_grace_seconds=5, stale_seconds=3)


def test_seats_are_independent():
    a, b = SeatMachine(), SeatMachine()
    feed(a, E, 0.0, 5.0)
    feed(b, O, 0.0, 5.0)
    assert a.state is St.VACANT and b.state is St.OCCUPIED
