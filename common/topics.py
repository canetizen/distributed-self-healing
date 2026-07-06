# Created by: Mustafa Can Caliskan, Jun 2026
# Description: DDS topic data types for the GBAD/IAMD tactical backbone and the
#              System Health Management control plane. Defined as Cyclone DDS
#              IdlStruct dataclasses so no external IDL compilation step is
#              needed. Tactical topics carry the air-defence data; health/control
#              topics carry the MAPE-K closed-loop messages.

from dataclasses import dataclass

from cyclonedds.idl import IdlStruct
from cyclonedds.idl.annotations import key
from cyclonedds.idl.types import float64, int32, int64

# --------------------------------------------------------------------------- #
# Tactical topics
# --------------------------------------------------------------------------- #


@dataclass
class Track(IdlStruct, typename="gbad.Track"):
    """A single sensor track (plot) emitted by the radar/sensor node."""

    track_id: int32 = 0
    sensor_id: str = ""
    x: float64 = 0.0
    y: float64 = 0.0
    z: float64 = 0.0
    velocity: float64 = 0.0
    timestamp_ns: int64 = 0
    trace_id: str = ""
    corrupt: bool = False

    key("sensor_id")


@dataclass
class AirPicture(IdlStruct, typename="gbad.AirPicture"):
    """Fused air picture published by the C2/TEWA node."""

    picture_id: int64 = 0
    track_count: int32 = 0
    timestamp_ns: int64 = 0
    trace_id: str = ""


@dataclass
class ThreatEval(IdlStruct, typename="gbad.ThreatEval"):
    """Threat evaluation / weapon-assignment recommendation from C2/TEWA."""

    track_id: int32 = 0
    threat_level: int32 = 0
    recommended_effector: str = ""
    timestamp_ns: int64 = 0
    trace_id: str = ""

    key("track_id")


@dataclass
class EngagementCmd(IdlStruct, typename="gbad.EngagementCmd"):
    """Engagement command issued by the effector/fire-control node."""

    track_id: int32 = 0
    effector_id: str = ""
    action: str = ""  # "engage" | "hold"
    timestamp_ns: int64 = 0
    trace_id: str = ""

    key("track_id")


# --------------------------------------------------------------------------- #
# Health / control topics (MAPE-K closed loop)
# --------------------------------------------------------------------------- #


@dataclass
class Heartbeat(IdlStruct, typename="shm.Heartbeat"):
    """Periodic liveliness/health beat from each tactical node."""

    node_id: str = ""
    seq: int64 = 0
    timestamp_ns: int64 = 0

    key("node_id")


@dataclass
class Anomaly(IdlStruct, typename="shm.Anomaly"):
    """A detected anomaly, emitted by a node or the SHM detector."""

    node_id: str = ""
    signal: str = ""
    value: float64 = 0.0
    detected_at_ns: int64 = 0
    trace_id: str = ""


@dataclass
class RootCause(IdlStruct, typename="shm.RootCause"):
    """Result of root-cause analysis for an anomaly."""

    node_id: str = ""
    cause: str = ""
    confidence: float64 = 0.0
    evidence: str = ""
    trace_id: str = ""


@dataclass
class ActionCmd(IdlStruct, typename="shm.ActionCmd"):
    """A remediation command from the actuator to a target node/host."""

    action_id: str = ""
    target: str = ""
    action: str = ""
    params: str = ""  # JSON-encoded parameters
    trace_id: str = ""

    key("action_id")


@dataclass
class ActionResult(IdlStruct, typename="shm.ActionResult"):
    """Outcome of a remediation action, used by the verifier and audit log."""

    action_id: str = ""
    status: str = ""  # "applied" | "failed" | "recommended"
    healed: bool = False
    detail: str = ""
    trace_id: str = ""

    key("action_id")


@dataclass
class FaultCmd(IdlStruct, typename="shm.FaultCmd"):
    """A controlled fault-injection request for reproducible experiments."""

    target: str = ""
    fault_type: str = ""
    params: str = ""  # JSON-encoded parameters

    key("target")
