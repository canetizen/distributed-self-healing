# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Rule-based root-cause analysis. Maps a detected signal (its name,
#              the affected node, and a numeric value) to a Decision describing
#              the cause and the remediation intent. Pure and side-effect free so
#              it can be unit-tested in isolation from DDS and Docker.

from __future__ import annotations

from dataclasses import dataclass, field

# Which node owns (produces) each tactical topic. Used to target a QoS recreate
# at the writer that holds the offending, immutable QoS.
TOPIC_PRODUCER = {
    "Track": "node1",
    "AirPicture": "node2",
    "ThreatEval": "node2",
    "EngagementCmd": "node3",
}


@dataclass
class Decision:
    """Remediation intent produced by RCA (the 'what', not the 'how')."""

    cause: str
    action: str
    target: str
    confidence: float
    params: dict = field(default_factory=dict)


def _topic_of(signal: str) -> str:
    """Extract the topic from a 'status:Topic' style signal name."""
    return signal.split(":", 1)[1] if ":" in signal else ""


def analyze(signal: str, node_id: str, value: float = 0.0) -> Decision | None:
    """Return a Decision for a signal, or None if no rule matches."""
    if signal == "liveliness_lost":
        return Decision(
            cause="node_down",
            action="restart_container",
            target=node_id,
            confidence=0.95,
        )

    if signal.startswith(("requested_incompatible_qos", "offered_incompatible_qos")):
        topic = _topic_of(signal)
        producer = TOPIC_PRODUCER.get(topic, node_id)
        # QoS is immutable: recreate the producer's writer with the correct,
        # compatible (RELIABLE + TRANSIENT_LOCAL) contract.
        return Decision(
            cause="qos_mismatch",
            action="recreate_writer",
            target=producer,
            confidence=0.9,
            params={"topic": topic},
        )

    if signal.startswith(("sample_lost", "deadline_missed")):
        return Decision(
            cause="comms_degrade",
            action="reroute",
            target=node_id,
            confidence=0.6,
            params={"topic": _topic_of(signal)},
        )

    return None
