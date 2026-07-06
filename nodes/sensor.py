# Created by: Mustafa Can Caliskan, Jun 2026
# Description: node1 — radar/sensor track producer. Publishes Track samples at a
#              configurable rate (corrupt plots are an optional observability
#              knob). Owns the Track writer whose QoS the fault injector degrades
#              and the actuator restores (Class-B QoS mismatch scenario).

from __future__ import annotations

import os
import random
import time

from common.health import new_trace_id
from common.node import TacticalNode
from common.topics import Track

TRACK_RATE_HZ = float(os.environ.get("TRACK_RATE_HZ", "5"))
CORRUPT_RATE = float(os.environ.get("CORRUPT_RATE", "0.0"))
SENSOR_ID = os.environ.get("NODE_ID", "node1")


class SensorNode(TacticalNode):
    def __init__(self) -> None:
        super().__init__(SENSOR_ID)
        self.add_writer("track", "Track", Track)

    def run(self) -> None:
        period = 1.0 / TRACK_RATE_HZ if TRACK_RATE_HZ > 0 else 0.2
        track_id = 0
        while not self._stop.is_set():
            track_id += 1
            corrupt = random.random() < CORRUPT_RATE
            sample = Track(
                track_id=track_id,
                sensor_id=self.node_id,
                x=random.uniform(-100, 100),
                y=random.uniform(-100, 100),
                z=random.uniform(0, 20),
                velocity=random.uniform(0, 300),
                timestamp_ns=time.time_ns(),
                trace_id=new_trace_id(),
                corrupt=corrupt,
            )
            # writer() is re-read each iteration: a QoS recreate swaps it.
            self.writer("track").write(sample)
            self.telemetry.track_rate.add(1, self.telemetry.attrs(topic="Track"))
            self._stop.wait(period)


def main() -> None:
    node = SensorNode()
    node.start()
    try:
        node.run()
    finally:
        node.stop()


if __name__ == "__main__":
    main()
