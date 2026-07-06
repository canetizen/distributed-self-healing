# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Reusable health-plane helpers shared by the tactical nodes: a
#              background heartbeat publisher, an anomaly self-reporter, and a
#              DDS StatusListener that turns liveliness/deadline/incompatible-QoS
#              and sample-lost statuses into both OpenTelemetry metrics and DDS
#              Anomaly messages for the SHM control plane.

from __future__ import annotations

import threading
import time
import uuid

from cyclonedds.core import Listener
from cyclonedds.pub import DataWriter

from common.dds import take_valid
from common.otel import Telemetry
from common.topics import Anomaly, Heartbeat

HEARTBEAT_PERIOD_S = 1.0


def new_trace_id() -> str:
    return uuid.uuid4().hex


class HeartbeatPublisher:
    """Publishes a Heartbeat sample on a fixed period from a daemon thread."""

    def __init__(self, writer: DataWriter, node_id: str) -> None:
        self._writer = writer
        self._node_id = node_id
        self._seq = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(HEARTBEAT_PERIOD_S):
            self._seq += 1
            self._writer.write(
                Heartbeat(
                    node_id=self._node_id,
                    seq=self._seq,
                    timestamp_ns=time.time_ns(),
                )
            )


class AnomalyReporter:
    """Publishes self-reported anomalies onto the Anomaly topic."""

    def __init__(self, writer: DataWriter, node_id: str) -> None:
        self._writer = writer
        self._node_id = node_id

    def report(
        self,
        signal: str,
        value: float = 0.0,
        trace_id: str | None = None,
    ) -> str:
        trace_id = trace_id or new_trace_id()
        self._writer.write(
            Anomaly(
                node_id=self._node_id,
                signal=signal,
                value=value,
                detected_at_ns=time.time_ns(),
                trace_id=trace_id,
            )
        )
        return trace_id


class StatusListener(Listener):
    """Bridges DDS entity statuses to telemetry + anomaly self-reports.

    Attached to a tactical reader/writer. Records matched counts (recovery
    signal) and surfaces the silent-failure statuses (incompatible QoS, sample
    lost, missed deadline) that would otherwise go unnoticed.
    """

    def __init__(
        self,
        telemetry: Telemetry,
        reporter: AnomalyReporter,
        topic_name: str,
        role: str,
        on_data=None,
    ) -> None:
        super().__init__()
        self._t = telemetry
        self._reporter = reporter
        self._topic = topic_name
        self._role = role  # "reader" | "writer"
        self._on_data = on_data

    # --- data ----------------------------------------------------------- #
    def on_data_available(self, _reader) -> None:
        if self._on_data is None:
            return
        for sample in take_valid(self.reader):
            self._on_data(sample)

    # --- recovery / matched -------------------------------------------- #
    def on_subscription_matched(self, _reader, status) -> None:
        self._t.matched.set(
            status.current_count,
            self._t.attrs(topic=self._topic, role="reader"),
        )

    def on_publication_matched(self, _writer, status) -> None:
        self._t.matched.set(
            status.current_count,
            self._t.attrs(topic=self._topic, role="writer"),
        )

    # --- silent failures ----------------------------------------------- #
    def on_requested_incompatible_qos(self, _reader, status) -> None:
        self._t.qos_incompatible.add(1, self._t.attrs(topic=self._topic, role="reader"))
        self._reporter.report(
            f"requested_incompatible_qos:{self._topic}",
            float(status.last_policy_id),
        )

    def on_offered_incompatible_qos(self, _writer, status) -> None:
        self._t.qos_incompatible.add(1, self._t.attrs(topic=self._topic, role="writer"))
        self._reporter.report(
            f"offered_incompatible_qos:{self._topic}",
            float(status.last_policy_id),
        )

    def on_sample_lost(self, _reader, status) -> None:
        self._t.sample_lost.add(1, self._t.attrs(topic=self._topic))
        self._reporter.report(f"sample_lost:{self._topic}", float(status.total_count))

    def on_requested_deadline_missed(self, _reader, status) -> None:
        self._t.deadline_missed.add(1, self._t.attrs(topic=self._topic))
        self._reporter.report(
            f"deadline_missed:{self._topic}", float(status.total_count)
        )
