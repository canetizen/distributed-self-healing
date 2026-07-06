# Created by: Mustafa Can Caliskan, Jun 2026
# Description: node2 — Command & Control / Threat Evaluation and Weapon
#              Assignment. Subscribes to Track (RELIABLE + TRANSIENT_LOCAL: the
#              correct RxO contract), fuses an AirPicture, and emits ThreatEval
#              recommendations. Records track rate, latency and corrupt-plot
#              errors as OpenTelemetry metrics.

from __future__ import annotations

import os
import time

from common.dds import make_reader, make_topic, tactical_qos
from common.health import StatusListener
from common.node import TacticalNode
from common.topics import AirPicture, ThreatEval, Track

PICTURE_PERIOD_S = float(os.environ.get("PICTURE_PERIOD_S", "1.0"))
NODE_ID = os.environ.get("NODE_ID", "node2")


class C2Node(TacticalNode):
    def __init__(self) -> None:
        super().__init__(NODE_ID)
        self.add_writer("air_picture", "AirPicture", AirPicture)
        self.add_writer("threat_eval", "ThreatEval", ThreatEval)
        self._track_count = 0

        track_topic = make_topic(self.participant, "Track", Track)
        # Reader requests RELIABLE + TRANSIENT_LOCAL; if the producer's writer is
        # degraded, this reader fires requested_incompatible_qos.
        self._track_reader = make_reader(
            self.participant,
            track_topic,
            tactical_qos(reliable=True, transient_local=True),
            listener=StatusListener(
                self.telemetry,
                self.reporter,
                "Track",
                role="reader",
                on_data=self._on_track,
            ),
        )

    def _on_track(self, track: Track) -> None:
        self._track_count += 1
        latency_ms = (time.time_ns() - track.timestamp_ns) / 1e6
        self.telemetry.track_latency.record(
            latency_ms, self.telemetry.attrs(topic="Track")
        )
        if track.corrupt:
            self.telemetry.track_errors.add(1, self.telemetry.attrs(topic="Track"))
            return

        threat_level = min(5, int(track.velocity // 60))
        self.writer("threat_eval").write(
            ThreatEval(
                track_id=track.track_id,
                threat_level=threat_level,
                recommended_effector="node3",
                timestamp_ns=time.time_ns(),
                trace_id=track.trace_id,
            )
        )

    def run(self) -> None:
        picture_id = 0
        while not self._stop.is_set():
            picture_id += 1
            self.writer("air_picture").write(
                AirPicture(
                    picture_id=picture_id,
                    track_count=self._track_count,
                    timestamp_ns=time.time_ns(),
                    trace_id="",
                )
            )
            self._stop.wait(PICTURE_PERIOD_S)


def main() -> None:
    node = C2Node()
    node.start()
    try:
        node.run()
    finally:
        node.stop()


if __name__ == "__main__":
    main()
