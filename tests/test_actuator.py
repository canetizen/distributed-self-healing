# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Unit tests for the hybrid actuator dispatch: infra actions run an
#              Ansible playbook, QoS recreate routes to the DDS path, unknown
#              actions are advisory, and dry-run reports without applying. Uses an
#              injected playbook runner so no Ansible/DDS is required.

from shm.actuator import (
    ACTION_REGISTRY,
    APPLIED,
    DRY_RUN,
    FAILED,
    RECOMMENDED,
    Actuator,
)
from shm.rca import Decision


def _decision(action, target="node1"):
    return Decision(cause="c", action=action, target=target, confidence=1.0)


def test_restart_runs_playbook():
    calls = []

    def runner(playbook, target, dry_run):
        calls.append((playbook, target, dry_run))
        return 0, "ok"

    act = Actuator(action_writer=None, playbook_runner=runner, dry_run=False)
    _id, status, detail = act.execute(_decision("restart_container"), "t1")
    assert status == APPLIED
    assert calls == [("restart_node.yml", "node1", False)]
    assert "restart_node.yml" in detail


def test_playbook_failure_is_reported():
    def runner(playbook, target, dry_run):
        return 2, "boom"

    act = Actuator(action_writer=None, playbook_runner=runner, dry_run=False)
    _id, status, _detail = act.execute(_decision("reroute"), "node2")
    assert status == FAILED


def test_dry_run_does_not_apply():
    def runner(playbook, target, dry_run):
        assert dry_run is True
        return 0, "check ok"

    act = Actuator(action_writer=None, playbook_runner=runner, dry_run=True)
    _id, status, _detail = act.execute(_decision("reroute"), "node2")
    assert status == DRY_RUN


def test_unknown_action_is_advisory():
    act = Actuator(action_writer=None, playbook_runner=lambda *a: (0, ""))
    _id, status, _detail = act.execute(_decision("teleport"), "node1")
    assert status == RECOMMENDED


def test_qos_recreate_routes_to_dds_not_playbook():
    assert ACTION_REGISTRY["recreate_writer"].kind == "dds"
    assert ACTION_REGISTRY["restart_container"].kind == "playbook"
