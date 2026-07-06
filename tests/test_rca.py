# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Unit tests for the rule-based root-cause analysis. RCA is pure, so
#              these run without DDS, Docker or VictoriaMetrics.

from shm import rca


def test_liveliness_maps_to_restart():
    decision = rca.analyze("liveliness_lost", "node1", 6.0)
    assert decision is not None
    assert decision.cause == "node_down"
    assert decision.action == "restart_container"
    assert decision.target == "node1"


def test_qos_mismatch_targets_topic_producer():
    # Detected on the consumer (node2) but remediated at the producer (node1).
    decision = rca.analyze("requested_incompatible_qos:Track", "node2")
    assert decision is not None
    assert decision.cause == "qos_mismatch"
    assert decision.action == "recreate_writer"
    assert decision.target == "node1"
    assert decision.params["topic"] == "Track"


def test_offered_incompatible_also_recreates_writer():
    decision = rca.analyze("offered_incompatible_qos:ThreatEval", "node2")
    assert decision is not None
    assert decision.target == "node2"
    assert decision.params["topic"] == "ThreatEval"


def test_comms_degrade_maps_to_reroute():
    decision = rca.analyze("sample_lost:Track", "node2")
    assert decision is not None
    assert decision.cause == "comms_degrade"
    assert decision.action == "reroute"


def test_unknown_signal_returns_none():
    assert rca.analyze("totally_unknown", "node1") is None
