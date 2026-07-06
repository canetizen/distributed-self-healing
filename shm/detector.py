# Created by: Mustafa Can Caliskan, Jun 2026
# Description: SHM detector / control-loop entry point (node4). Detection is
#              driven by push DDS signals — heartbeat liveliness plus the nodes'
#              self-reported QoS/data-plane anomalies — which then drive
#              RCA -> actuator -> verifier and write an append-only,
#              trace_id-keyed audit trail.

from __future__ import annotations

import json
import os
import queue
import time

from cyclonedds.core import Listener

from common.dds import (
    control_qos,
    heartbeat_qos,
    make_participant,
    make_reader,
    make_topic,
    make_writer,
    take_valid,
)
from common.health import new_trace_id
from common.logging import get_logger
from common.topics import ActionCmd, ActionResult, Anomaly, Heartbeat
from shm import rca, verifier
from shm.actuator import APPLIED, Actuator
from shm.state import HealthState

TICK_S = float(os.environ.get("DETECTOR_TICK_S", "2.0"))
LIVELINESS_TIMEOUT_S = float(os.environ.get("LIVELINESS_TIMEOUT_S", "5.0"))
COOLDOWN_S = float(os.environ.get("COOLDOWN_S", "30.0"))
AUDIT_LOG = os.environ.get("SHM_AUDIT_LOG", "audit.jsonl")


class _HeartbeatListener(Listener):
    def __init__(self, state: HealthState) -> None:
        super().__init__()
        self._state = state

    def on_data_available(self, _reader) -> None:
        for hb in take_valid(self.reader):
            self._state.mark_seen(hb.node_id)


class _AnomalyListener(Listener):
    def __init__(self, state: HealthState, sink: queue.Queue) -> None:
        super().__init__()
        self._state = state
        self._sink = sink

    def on_data_available(self, _reader) -> None:
        for anomaly in take_valid(self.reader):
            if "incompatible_qos" in anomaly.signal and ":" in anomaly.signal:
                self._state.mark_incompatible(anomaly.signal.split(":", 1)[1])
            self._sink.put(anomaly)


class Detector:
    def __init__(self) -> None:
        self.state = HealthState()
        self.log = get_logger("node4")
        self._anomalies: queue.Queue[Anomaly] = queue.Queue()
        self._cooldowns: dict[tuple[str, str], float] = {}

        self.participant = make_participant()
        hb_topic = make_topic(self.participant, "Heartbeat", Heartbeat)
        self._hb_reader = make_reader(
            self.participant,
            hb_topic,
            heartbeat_qos(),
            listener=_HeartbeatListener(self.state),
        )
        an_topic = make_topic(self.participant, "Anomaly", Anomaly)
        self._an_reader = make_reader(
            self.participant,
            an_topic,
            control_qos(),
            listener=_AnomalyListener(self.state, self._anomalies),
        )
        action_topic = make_topic(self.participant, "ActionCmd", ActionCmd)
        action_writer = make_writer(self.participant, action_topic, control_qos())
        result_topic = make_topic(self.participant, "ActionResult", ActionResult)
        self._result_writer = make_writer(self.participant, result_topic, control_qos())

        self._actuator = Actuator(action_writer)

    # ------------------------------------------------------------------ #
    # Detection sources
    # ------------------------------------------------------------------ #
    def _liveliness_signals(self) -> list[tuple[str, str, float]]:
        signals = []
        for node in self.state.known_nodes():
            age = self.state.age(node)
            if age is not None and age > LIVELINESS_TIMEOUT_S:
                signals.append(("liveliness_lost", node, age))
        return signals

    def _anomaly_signals(self) -> list[tuple[str, str, float, str]]:
        signals = []
        while True:
            try:
                anomaly = self._anomalies.get_nowait()
            except queue.Empty:
                break
            signals.append(
                (anomaly.signal, anomaly.node_id, anomaly.value, anomaly.trace_id)
            )
        return signals

    # ------------------------------------------------------------------ #
    # Loop
    # ------------------------------------------------------------------ #
    def _in_cooldown(self, cause: str, target: str) -> bool:
        last = self._cooldowns.get((cause, target))
        return last is not None and (time.monotonic() - last) < COOLDOWN_S

    def _handle(self, signal: str, node: str, value: float, trace_id: str) -> None:
        decision = rca.analyze(signal, node, value)
        if decision is None or self._in_cooldown(decision.cause, decision.target):
            return
        self._cooldowns[(decision.cause, decision.target)] = time.monotonic()

        self._audit(
            "detected",
            trace_id,
            signal=signal,
            node=node,
            cause=decision.cause,
            action=decision.action,
            target=decision.target,
        )

        started = time.monotonic()
        action_id, status, detail = self._actuator.execute(decision, trace_id)
        healed = False
        verify_detail = detail
        if status == APPLIED:
            healed, verify_detail = verifier.verify(decision, self.state, started)

        if healed:
            # Fault resolved — drop the debounce immediately so a genuine
            # recurrence of the same (cause, target) is acted on at once instead
            # of being suppressed for the remainder of COOLDOWN_S. The cooldown is
            # only meant to stop us re-firing while a remediation is still
            # in-flight, not after it has demonstrably healed.
            self._cooldowns.pop((decision.cause, decision.target), None)

        self._result_writer.write(
            ActionResult(
                action_id=action_id,
                status=status,
                healed=healed,
                detail=verify_detail,
                trace_id=trace_id,
            )
        )
        self._audit(
            "remediated",
            trace_id,
            cause=decision.cause,
            action=decision.action,
            target=decision.target,
            status=status,
            healed=healed,
            detail=verify_detail,
            action_detail=detail,
        )

    def run(self) -> None:
        self._audit("detector_started", new_trace_id())
        while True:
            for sig, node, val in self._liveliness_signals():
                self._handle(sig, node, val, new_trace_id())
            for sig, node, val, trace_id in self._anomaly_signals():
                self._handle(sig, node, val, trace_id or new_trace_id())
            time.sleep(TICK_S)

    # ------------------------------------------------------------------ #
    # Audit trail
    # ------------------------------------------------------------------ #
    def _audit(self, event: str, trace_id: str, **fields) -> None:
        record = {
            "ts": time.time(),
            "event": event,
            "trace_id": trace_id,
            **fields,
        }
        line = json.dumps(record)
        # Human-readable to stdout + node4.log; structured to the audit jsonl.
        self.log.info(line)
        try:
            with open(AUDIT_LOG, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


def main() -> None:
    Detector().run()


if __name__ == "__main__":
    main()
