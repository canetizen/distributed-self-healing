# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Verifier — closes the loop by confirming a remediation actually
#              healed the fault. Polls the shared HealthState after an action and
#              decides healed/not-healed. No remediation is considered done until
#              the signal returns to normal.

from __future__ import annotations

import time

from shm.rca import Decision
from shm.state import HealthState

FRESH_WINDOW_S = 4.0


def verify(
    decision: Decision,
    state: HealthState,
    started_at: float,
    timeout_s: float = 15.0,
    poll_s: float = 1.0,
) -> tuple[bool, str]:
    """Return (healed, detail) for an applied decision."""
    deadline = time.monotonic() + timeout_s

    if decision.action == "restart_container":
        while time.monotonic() < deadline:
            if state.seen_within(decision.target, FRESH_WINDOW_S):
                return True, f"{decision.target} heartbeating again"
            time.sleep(poll_s)
        return False, f"{decision.target} still silent after {timeout_s}s"

    if decision.action == "recreate_writer":
        topic = decision.params.get("topic", "")
        # The triggering mismatch is, by definition, at/after the detection time;
        # healing means the writer was recreated and no *new* mismatch is seen for
        # a sustained quiet window. The marker resets whenever a fresh event lands.
        quiet_needed_s = 3.0
        marker = time.monotonic()
        while time.monotonic() < deadline:
            time.sleep(poll_s)
            if state.incompatible_since(topic, marker):
                marker = time.monotonic()  # still mismatching; restart the timer
            elif time.monotonic() - marker >= quiet_needed_s:
                return True, f"QoS renegotiated; {topic} stable"
        return False, f"QoS mismatch persists on {topic}"

    if decision.action == "reroute":
        # Comms were degraded (netem); healing means the node is reachable again,
        # evidenced by fresh heartbeats after the impairment was cleared.
        while time.monotonic() < deadline:
            if state.seen_within(decision.target, FRESH_WINDOW_S):
                return True, f"{decision.target} comms restored"
            time.sleep(poll_s)
        return False, f"{decision.target} comms still degraded after {timeout_s}s"

    return False, "advisory action; not auto-verified"
