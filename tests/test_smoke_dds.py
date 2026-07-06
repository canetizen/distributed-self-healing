# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Smoke test that exercises the real DDS stack when cyclonedds is
#              installed: a tactical round trip plus a deliberate reliability QoS
#              mismatch that must raise the incompatible-QoS status. Skipped
#              automatically where cyclonedds is unavailable.

import time

import pytest

pytest.importorskip("cyclonedds")

from cyclonedds.core import Listener  # noqa: E402

from common.dds import (  # noqa: E402
    make_participant,
    make_reader,
    make_topic,
    make_writer,
    tactical_qos,
)
from common.topics import Track  # noqa: E402


def test_tactical_round_trip():
    participant = make_participant()
    topic = make_topic(participant, "SmokeTrack", Track)
    writer = make_writer(participant, topic, tactical_qos())
    reader = make_reader(participant, topic, tactical_qos())
    time.sleep(0.5)
    writer.write(Track(track_id=7, sensor_id="node1", velocity=42.0))
    time.sleep(0.5)
    samples = reader.take(N=10)
    assert samples and samples[0].track_id == 7


def test_reliability_qos_mismatch_fires_status():
    fired = {"requested": False, "offered": False}

    class ReaderListener(Listener):
        def on_requested_incompatible_qos(self, _reader, _status):
            fired["requested"] = True

    class WriterListener(Listener):
        def on_offered_incompatible_qos(self, _writer, _status):
            fired["offered"] = True

    participant = make_participant()
    topic = make_topic(participant, "SmokeMismatch", Track)
    # Best-effort writer vs reliable reader => RxO violation. References are held
    # so the entities are not garbage-collected before discovery completes.
    writer = make_writer(
        participant, topic, tactical_qos(reliable=False), listener=WriterListener()
    )
    reader = make_reader(
        participant, topic, tactical_qos(reliable=True), listener=ReaderListener()
    )
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not (fired["requested"] and fired["offered"]):
        time.sleep(0.2)
    assert writer is not None and reader is not None
    assert fired["requested"], "requested_incompatible_qos did not fire"
    assert fired["offered"], "offered_incompatible_qos did not fire"
