# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Hands-off fault-injection campaign runner. Injects each fault
#              scenario on a timeline, observes the SHM control plane's
#              ActionResult stream over DDS, measures detect-to-heal latency, and
#              prints a pass/fail report. One command runs the whole experiment so
#              no fault has to be triggered by hand.

from __future__ import annotations

import argparse
import queue
import time
from dataclasses import dataclass

from cyclonedds.core import Listener

from common.dds import (
    control_qos,
    make_participant,
    make_reader,
    make_topic,
    make_writer,
    take_valid,
)
from common.topics import ActionResult, FaultCmd
from faultinjector import inject


@dataclass
class Scenario:
    """One experiment: how to inject it and how long to wait for healing."""

    name: str
    description: str
    apply: callable
    wait_s: float = 20.0
    # Substring the healed ActionResult.detail must contain for this scenario.
    # Results stream over a shared topic, so a previous scenario's late-arriving
    # heal must not be miscredited to the next one — match on the remediation's
    # own signature instead of taking the first healed result off the wire.
    expect: str = ""


class _ResultListener(Listener):
    def __init__(self, sink: queue.Queue) -> None:
        super().__init__()
        self._sink = sink

    def on_data_available(self, _reader) -> None:
        for result in take_valid(self.reader):
            self._sink.put(result)


def _scenarios(target_sensor: str) -> list[Scenario]:
    """Class-A and Class-B scenarios. QoS faults go over DDS (no Docker); the
    crash fault uses the Docker API via the inject module."""
    return [
        Scenario(
            "qos_reliability",
            "Degrade Track writer to BEST_EFFORT -> reliable reader mismatch",
            lambda: inject.qos_mismatch(target_sensor, "qos_reliability", "Track"),
            expect="QoS renegotiated",
        ),
        Scenario(
            "qos_durability",
            "Degrade Track writer to VOLATILE -> transient-local reader mismatch",
            lambda: inject.qos_mismatch(target_sensor, "qos_durability", "Track"),
            expect="QoS renegotiated",
        ),
        Scenario(
            "crash",
            "Kill the sensor container -> liveliness lost -> restart",
            lambda: inject.crash(target_sensor),
            expect="heartbeating again",
        ),
    ]


class Campaign:
    def __init__(self) -> None:
        self.participant = make_participant()
        self._results: queue.Queue[ActionResult] = queue.Queue()
        result_topic = make_topic(self.participant, "ActionResult", ActionResult)
        self._result_reader = make_reader(
            self.participant,
            result_topic,
            # Live-only: never replay a prior run's healed results from the
            # writer's transient-local history, which would falsely satisfy the
            # first scenario before its own remediation has even happened.
            control_qos(durable=False),
            listener=_ResultListener(self._results),
        )
        # Keep a FaultCmd writer warm so DDS-based injections deliver promptly.
        fault_topic = make_topic(self.participant, "FaultCmd", FaultCmd)
        self._fault_writer = make_writer(self.participant, fault_topic, control_qos())

    def _drain(self) -> None:
        while not self._results.empty():
            self._results.get_nowait()

    def _await_heal(self, deadline: float, expect: str = "") -> tuple[bool, str]:
        while time.monotonic() < deadline:
            try:
                result = self._results.get(timeout=0.5)
            except queue.Empty:
                continue
            if result.healed and (not expect or expect in result.detail):
                return True, result.detail
        return False, "no healed ActionResult before timeout"

    def run(self, scenarios: list[Scenario]) -> int:
        print(f"{'SCENARIO':<18}{'RESULT':<8}{'LATENCY':<10}DETAIL")
        print("-" * 72)
        failures = 0
        for scenario in scenarios:
            self._drain()
            started = time.monotonic()
            scenario.apply()
            healed, detail = self._await_heal(
                started + scenario.wait_s, scenario.expect
            )
            latency = time.monotonic() - started
            status = "PASS" if healed else "FAIL"
            failures += 0 if healed else 1
            print(f"{scenario.name:<18}{status:<8}{latency:>6.1f}s   {detail}")
            # Brief settle so scenarios do not overlap.
            time.sleep(3)
        print("-" * 72)
        print(f"{len(scenarios) - failures}/{len(scenarios)} scenarios healed")
        return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GBAD/IAMD fault campaign")
    parser.add_argument("--sensor", default="node1")
    parser.add_argument(
        "--only",
        default="",
        help="comma-separated scenario names to run (default: all)",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    scenarios = _scenarios(args.sensor)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        scenarios = [s for s in scenarios if s.name in wanted]
    raise SystemExit(Campaign().run(scenarios))


if __name__ == "__main__":
    main()
