# Created by: Mustafa Can Caliskan, Jun 2026
# Description: TacticalNode base class shared by the sensor, C2/TEWA and effector
#              nodes. Provides the common health plane (participant, heartbeat,
#              anomaly reporter), command handling (FaultCmd to inject a QoS
#              mismatch, ActionCmd to remediate it), and a registry of
#              recreatable writers. QoS is immutable, so both injection and
#              remediation work by recreating the writer with new QoS.

from __future__ import annotations

import json
import queue
import signal
import threading
from dataclasses import dataclass

from cyclonedds.core import Listener
from cyclonedds.pub import DataWriter
from cyclonedds.topic import Topic

from common.dds import (
    control_qos,
    heartbeat_qos,
    make_participant,
    make_reader,
    make_topic,
    make_writer,
    tactical_qos,
    take_valid,
)
from common.health import AnomalyReporter, HeartbeatPublisher, StatusListener
from common.logging import get_logger
from common.otel import Telemetry
from common.topics import ActionCmd, Anomaly, FaultCmd, Heartbeat


@dataclass
class _ManagedWriter:
    """Tracks a tactical writer plus the QoS knobs so it can be recreated."""

    topic: Topic
    datatype: type
    reliable: bool
    transient_local: bool
    writer: DataWriter


class _CommandListener(Listener):
    """Hands FaultCmd/ActionCmd samples to a worker queue.

    Commands recreate DDS entities, which must never happen inside a listener
    callback (it deadlocks the DDS core). So we only enqueue here and let the
    node's worker thread do the work off the callback path.
    """

    def __init__(self, tag: str, sink: queue.Queue) -> None:
        super().__init__()
        self._tag = tag
        self._sink = sink

    def on_data_available(self, _reader) -> None:
        for sample in take_valid(self.reader):
            self._sink.put((self._tag, sample))


class TacticalNode:
    """Base for the three tactical nodes."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id
        self.log = get_logger(node_id)
        self.telemetry = Telemetry(node_id)
        self.participant = make_participant()
        self._writers: dict[str, _ManagedWriter] = {}
        self._stop = threading.Event()
        self._commands: queue.Queue[tuple[str, object]] = queue.Queue()
        self._worker = threading.Thread(target=self._command_worker, daemon=True)

        # Health plane: heartbeat + anomaly self-reporting.
        hb_topic = make_topic(self.participant, "Heartbeat", Heartbeat)
        hb_writer = make_writer(self.participant, hb_topic, heartbeat_qos())
        self._heartbeat = HeartbeatPublisher(hb_writer, node_id)

        anomaly_topic = make_topic(self.participant, "Anomaly", Anomaly)
        anomaly_writer = make_writer(self.participant, anomaly_topic, control_qos())
        self.reporter = AnomalyReporter(anomaly_writer, node_id)

        # Command plane: faults to inject, actions to apply.
        fault_topic = make_topic(self.participant, "FaultCmd", FaultCmd)
        self._fault_reader = make_reader(
            self.participant,
            fault_topic,
            control_qos(),
            listener=_CommandListener("fault", self._commands),
        )
        action_topic = make_topic(self.participant, "ActionCmd", ActionCmd)
        self._action_reader = make_reader(
            self.participant,
            action_topic,
            control_qos(),
            listener=_CommandListener("action", self._commands),
        )

    # ------------------------------------------------------------------ #
    # Managed writers
    # ------------------------------------------------------------------ #
    def add_writer(self, name: str, topic_name: str, datatype: type) -> None:
        """Register a tactical writer with the correct (reliable, transient)
        QoS contract."""
        topic = make_topic(self.participant, topic_name, datatype)
        self._writers[name] = self._build_writer(
            name, topic, datatype, reliable=True, transient_local=True
        )

    def writer(self, name: str) -> DataWriter:
        return self._writers[name].writer

    def _build_writer(
        self,
        name: str,
        topic: Topic,
        datatype: type,
        reliable: bool,
        transient_local: bool,
    ) -> _ManagedWriter:
        listener = StatusListener(
            self.telemetry, self.reporter, topic.name, role="writer"
        )
        writer = make_writer(
            self.participant,
            topic,
            tactical_qos(reliable=reliable, transient_local=transient_local),
            listener=listener,
        )
        return _ManagedWriter(topic, datatype, reliable, transient_local, writer)

    def _recreate(self, name: str, reliable: bool, transient_local: bool) -> None:
        mw = self._writers[name]
        self._writers[name] = self._build_writer(
            name, mw.topic, mw.datatype, reliable, transient_local
        )

    # ------------------------------------------------------------------ #
    # Command handling
    # ------------------------------------------------------------------ #
    def _command_worker(self) -> None:
        """Process queued commands off the listener callback path, where DDS
        entity recreation is safe."""
        while not self._stop.is_set():
            try:
                tag, cmd = self._commands.get(timeout=0.5)
            except queue.Empty:
                continue
            if tag == "fault":
                self._handle_fault(cmd)
            else:
                self._handle_action(cmd)

    def _writer_for_topic(self, topic_name: str) -> str | None:
        for name, mw in self._writers.items():
            if mw.topic.name == topic_name:
                return name
        return None

    def _handle_fault(self, cmd: FaultCmd) -> None:
        if cmd.target != self.node_id:
            return
        params = json.loads(cmd.params) if cmd.params else {}
        name = self._writer_for_topic(params.get("topic", ""))
        if name is None:
            return
        if cmd.fault_type == "qos_reliability":
            # Degrade the offered reliability -> RxO mismatch with reliable readers.
            self._recreate(name, reliable=False, transient_local=True)
            self.log.warning("FAULT qos_reliability: %s writer -> BEST_EFFORT", name)
        elif cmd.fault_type == "qos_durability":
            self._recreate(name, reliable=True, transient_local=False)
            self.log.warning("FAULT qos_durability: %s writer -> VOLATILE", name)

    def _handle_action(self, cmd: ActionCmd) -> None:
        if cmd.target != self.node_id:
            return
        params = json.loads(cmd.params) if cmd.params else {}
        name = self._writer_for_topic(params.get("topic", ""))
        if cmd.action == "recreate_writer" and name is not None:
            # Restore the correct, compatible QoS contract.
            self._recreate(name, reliable=True, transient_local=True)
            self.log.info(
                "ACTION recreate_writer: %s writer -> RELIABLE+TRANSIENT_LOCAL", name
            )

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        self.log.info("%s starting", self.node_id)
        self._heartbeat.start()
        self._worker.start()
        signal.signal(signal.SIGTERM, lambda *_: self._stop.set())
        signal.signal(signal.SIGINT, lambda *_: self._stop.set())

    def run(self) -> None:
        """Subclasses override to produce/consume tactical data."""
        raise NotImplementedError

    def stop(self) -> None:
        self._stop.set()
        self._heartbeat.stop()
