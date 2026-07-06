# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Unit tests for the SHM HealthState liveliness and QoS-mismatch
#              bookkeeping used by the detector and verifier.

import time

from shm.state import HealthState


def test_seen_within_and_age():
    state = HealthState()
    state.mark_seen("node1")
    assert state.seen_within("node1", 1.0)
    assert state.known_nodes() == ["node1"]
    assert state.age("node1") is not None
    assert not state.seen_within("ghost", 1.0)


def test_seen_window_expires():
    state = HealthState()
    state.mark_seen("node1")
    time.sleep(0.05)
    assert not state.seen_within("node1", 0.01)


def test_incompatible_since_marker():
    state = HealthState()
    marker = time.monotonic()
    assert not state.incompatible_since("Track", marker)
    state.mark_incompatible("Track")
    assert state.incompatible_since("Track", marker)
    # A marker in the future must not match an earlier event.
    assert not state.incompatible_since("Track", time.monotonic() + 10)
