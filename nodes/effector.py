# Created by: Mustafa Can Caliskan, Jun 2026
# Description: node3 — effector / fire-control console. Subscribes to ThreatEval
#              (RELIABLE + TRANSIENT_LOCAL) and issues EngagementCmd for tracks
#              above the engagement threshold. A dropped ThreatEval here is a
#              missed engagement, which is why the QoS contract must hold.

from __future__ import annotations

import os
import time

from common.dds import make_reader, make_topic, tactical_qos
from common.health import StatusListener
from common.node import TacticalNode
from common.topics import EngagementCmd, ThreatEval

ENGAGE_THRESHOLD = int(os.environ.get("ENGAGE_THRESHOLD", "3"))
NODE_ID = os.environ.get("NODE_ID", "node3")


class EffectorNode(TacticalNode):
    def __init__(self) -> None:
        super().__init__(NODE_ID)
        self.add_writer("engagement", "EngagementCmd", EngagementCmd)

        threat_topic = make_topic(self.participant, "ThreatEval", ThreatEval)
        self._threat_reader = make_reader(
            self.participant,
            threat_topic,
            tactical_qos(reliable=True, transient_local=True),
            listener=StatusListener(
                self.telemetry,
                self.reporter,
                "ThreatEval",
                role="reader",
                on_data=self._on_threat,
            ),
        )

    def _on_threat(self, threat: ThreatEval) -> None:
        action = "engage" if threat.threat_level >= ENGAGE_THRESHOLD else "hold"
        self.writer("engagement").write(
            EngagementCmd(
                track_id=threat.track_id,
                effector_id=self.node_id,
                action=action,
                timestamp_ns=time.time_ns(),
                trace_id=threat.trace_id,
            )
        )

    def run(self) -> None:
        # Engagement is event-driven via the reader listener; idle here.
        while not self._stop.is_set():
            self._stop.wait(1.0)


def main() -> None:
    node = EffectorNode()
    node.start()
    try:
        node.run()
    finally:
        node.stop()


if __name__ == "__main__":
    main()
