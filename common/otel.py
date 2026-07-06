# Created by: Mustafa Can Caliskan, Jun 2026
# Description: OpenTelemetry wiring shared by all nodes. Configures an OTLP
#              metric (and trace) pipeline pointing at the SHM collector, and
#              exposes the hand-written, scenario-specific instruments
#              (DDS QoS/liveliness signals and C2 track signals) that
#              auto-instrumentation cannot capture.

from __future__ import annotations

import os

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
    OTLPMetricExporter,
)
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

OTLP_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://node4:4317")
EXPORT_INTERVAL_MS = int(os.environ.get("OTEL_METRIC_EXPORT_INTERVAL_MS", "2000"))


class Telemetry:
    """Owns the OTel providers and the manual instruments for one node."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id
        resource = Resource.create({SERVICE_NAME: node_id, "node_id": node_id})

        reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=OTLP_ENDPOINT, insecure=True),
            export_interval_millis=EXPORT_INTERVAL_MS,
        )
        metrics.set_meter_provider(
            MeterProvider(resource=resource, metric_readers=[reader])
        )

        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=OTLP_ENDPOINT, insecure=True))
        )
        trace.set_tracer_provider(tracer_provider)

        meter = metrics.get_meter("gbad.shm")
        self.tracer = trace.get_tracer("gbad.shm")

        # DDS-level signals (manual: auto-instrumentation cannot see these).
        self.liveliness_state = meter.create_gauge(
            "dds.liveliness.state",
            description="1 if the peer is alive, 0 if liveliness was lost",
        )
        self.deadline_missed = meter.create_counter(
            "dds.deadline.missed",
            description="Count of missed deadlines on watched readers",
        )
        self.qos_incompatible = meter.create_counter(
            "dds.qos.incompatible",
            description="Count of incompatible-QoS status events",
        )
        self.sample_lost = meter.create_counter(
            "dds.sample.lost",
            description="Count of lost samples (data-plane loss signal)",
        )
        self.matched = meter.create_gauge(
            "dds.matched",
            description="Current pub/sub matched count (recovery signal)",
        )

        # C2 application signals.
        self.track_rate = meter.create_counter(
            "c2.track.rate",
            description="Tracks processed (rate computed downstream)",
        )
        self.track_errors = meter.create_counter(
            "c2.track.errors",
            description="Corrupt/invalid tracks observed",
        )
        self.track_latency = meter.create_histogram(
            "c2.track.latency",
            unit="ms",
            description="End-to-end track processing latency",
        )

    def attrs(self, **extra: str) -> dict[str, str]:
        """Build a bounded attribute set; node_id is always included."""
        return {"node_id": self.node_id, **extra}
