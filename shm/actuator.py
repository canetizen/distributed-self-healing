# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Actuator — the 'how' of remediation, as a hybrid dispatcher. The
#              RCA decision's action maps to either an Ansible playbook
#              (infrastructure faults: restart/reroute) or the in-process DDS
#              ActionCmd path (QoS renegotiation, which is application behaviour a
#              playbook cannot reach). Supports --check dry runs.

from __future__ import annotations

import json
import os
import subprocess
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cyclonedds.pub import DataWriter

    from shm.rca import Decision

APPLIED = "applied"
FAILED = "failed"
RECOMMENDED = "recommended"
DRY_RUN = "dry_run"

PLAYBOOK_DIR = os.environ.get("PLAYBOOK_DIR", "playbooks")
INVENTORY = os.environ.get(
    "ANSIBLE_INVENTORY", os.path.join(PLAYBOOK_DIR, "inventory.ini")
)
PLAYBOOK_TIMEOUT_S = float(os.environ.get("PLAYBOOK_TIMEOUT_S", "120"))


@dataclass
class ActionSpec:
    """How an RCA action is carried out."""

    kind: str  # "playbook" | "dds"
    playbook: str | None = None


# Intent (RCA action) -> execution mechanism. Infra faults run a ready Ansible
# playbook; the QoS recreate stays on the sub-second in-process DDS path.
ACTION_REGISTRY: dict[str, ActionSpec] = {
    "restart_container": ActionSpec("playbook", "restart_node.yml"),
    "reroute": ActionSpec("playbook", "reroute.yml"),
    "recreate_writer": ActionSpec("dds"),
}


def _default_playbook_runner(playbook: str, target: str, dry_run: bool):
    """Run an Ansible playbook; return (returncode, tail-of-output)."""
    cmd = [
        "ansible-playbook",
        "-i",
        INVENTORY,
        os.path.join(PLAYBOOK_DIR, playbook),
        "-e",
        f"target={target}",
    ]
    if dry_run:
        cmd.append("--check")
    env = {
        **os.environ,
        # Quiet the noise so the captured tail shows the real task result.
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_DEPRECATION_WARNINGS": "False",
        "ANSIBLE_SYSTEM_WARNINGS": "False",
    }
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=PLAYBOOK_TIMEOUT_S, env=env
    )
    # Ansible writes the task result / failure message to stdout; keep its tail.
    output = (proc.stdout or proc.stderr).strip()
    return proc.returncode, output[-400:]


class Actuator:
    """Applies remediation decisions via playbooks or DDS, and reports the
    attempt. `playbook_runner` is injectable for testing."""

    def __init__(
        self,
        action_writer: DataWriter,
        playbook_runner=None,
        dry_run: bool | None = None,
    ) -> None:
        self._action_writer = action_writer
        self._run_playbook = playbook_runner or _default_playbook_runner
        self._dry_run = (
            os.environ.get("ACTUATOR_DRY_RUN", "false").lower() == "true"
            if dry_run is None
            else dry_run
        )

    def execute(self, decision: Decision, trace_id: str) -> tuple[str, str, str]:
        """Return (action_id, status, detail)."""
        action_id = uuid.uuid4().hex
        spec = ACTION_REGISTRY.get(decision.action)
        if spec is None:
            return action_id, RECOMMENDED, f"advisory: {decision.action}"

        try:
            if spec.kind == "dds":
                self._send_recreate(decision, action_id, trace_id)
                return action_id, APPLIED, f"recreate_writer -> {decision.target}"
            return self._run_playbook_action(spec, decision, action_id)
        except Exception as exc:  # noqa: BLE001 - report any failure verbatim
            return action_id, FAILED, f"{type(exc).__name__}: {exc}"

    def _run_playbook_action(
        self, spec: ActionSpec, decision: Decision, action_id: str
    ) -> tuple[str, str, str]:
        rc, output = self._run_playbook(spec.playbook, decision.target, self._dry_run)
        if self._dry_run:
            return action_id, DRY_RUN, f"--check {spec.playbook}: {output}"
        status = APPLIED if rc == 0 else FAILED
        return action_id, status, f"{spec.playbook} rc={rc}: {output}"

    def _send_recreate(self, decision: Decision, action_id: str, trace_id: str) -> None:
        from common.topics import ActionCmd

        self._action_writer.write(
            ActionCmd(
                action_id=action_id,
                target=decision.target,
                action="recreate_writer",
                params=json.dumps(decision.params),
                trace_id=trace_id,
            )
        )
