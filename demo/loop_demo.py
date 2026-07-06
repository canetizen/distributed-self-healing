# Created by: Mustafa Can Caliskan, Jun 2026
# Description: In-process, Docker-free demonstration of the full MAPE-K loop for
#              the Class-B QoS-reliability scenario. Starts the sensor, C2 and SHM
#              detector in one process, injects a reliability QoS mismatch, and
#              asserts the loop detects, recreates the writer and verifies healing.
#              Exits 0 only if a healed remediation is recorded. Run with:
#              `python -m demo.loop_demo`.

from __future__ import annotations

import json
import os
import tempfile
import threading
import time

# Keep the demo self-contained: no metrics backend, isolated DDS domain, and a
# dedicated audit file. These must be set BEFORE importing the SHM modules, which
# read the environment at import time.
AUDIT_PATH = os.path.join(tempfile.gettempdir(), "loop_demo_audit.jsonl")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("DDS_DOMAIN_ID", "61")
os.environ.setdefault("CYCLONEDDS_URI", "")
os.environ.setdefault("SHM_AUDIT_LOG", AUDIT_PATH)

from faultinjector.inject import qos_mismatch  # noqa: E402
from nodes.c2_tewa import C2Node  # noqa: E402
from nodes.sensor import SensorNode  # noqa: E402
from shm.detector import Detector  # noqa: E402

WARMUP_S = 4.0
HEAL_TIMEOUT_S = 25.0


def run() -> int:
    audit_path = os.environ["SHM_AUDIT_LOG"]
    os.makedirs(os.path.dirname(audit_path) or ".", exist_ok=True)
    open(audit_path, "w", encoding="utf-8").close()

    sensor = SensorNode()
    c2 = C2Node()
    detector = Detector()
    for node in (sensor, c2):
        node.start()
    for target in (sensor.run, c2.run, detector.run):
        threading.Thread(target=target, daemon=True).start()

    print(">> warmup: tracks flowing, discovery settling")
    time.sleep(WARMUP_S)
    print(f">> C2 has received {c2._track_count} tracks")

    print(">> INJECT: qos_reliability on node1 / Track")
    qos_mismatch("node1", "qos_reliability", "Track")

    print(">> waiting for detect -> recreate -> verify")
    healed = _await_healed(audit_path, time.monotonic() + HEAL_TIMEOUT_S)

    print("\n===== AUDIT TRAIL =====")
    with open(audit_path, encoding="utf-8") as handle:
        for line in handle:
            print(line.rstrip())

    print("\nRESULT:", "PASS (loop closed, healed)" if healed else "FAIL")
    return 0 if healed else 1


def _await_healed(audit_path: str, deadline: float) -> bool:
    while time.monotonic() < deadline:
        with open(audit_path, encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                if record.get("event") == "remediated" and record.get("healed"):
                    return True
        time.sleep(1.0)
    return False


if __name__ == "__main__":
    raise SystemExit(run())
