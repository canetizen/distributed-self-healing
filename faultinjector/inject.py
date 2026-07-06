# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Reproducible fault-injection CLI. Class-A infrastructure faults
#              (crash, hang, network degrade/partition) are applied directly via
#              the Docker API; Class-B DDS QoS mismatches are requested over the
#              FaultCmd topic so the owning node recreates its writer with degraded
#              QoS. One command per experiment keeps runs repeatable.

from __future__ import annotations

import argparse
import json
import time

ETH = "eth0"


def _docker():
    import docker

    return docker.from_env()


def crash(target: str) -> str:
    _docker().containers.get(target).kill()
    return f"killed {target}"


def hang(target: str) -> str:
    _docker().containers.get(target).pause()
    return f"paused (hung) {target}"


def resume(target: str) -> str:
    _docker().containers.get(target).unpause()
    return f"unpaused {target}"


def netem(target: str, delay_ms: int = 0, loss_pct: int = 0) -> str:
    parts = []
    if delay_ms:
        parts.append(f"delay {delay_ms}ms")
    if loss_pct:
        parts.append(f"loss {loss_pct}%")
    spec = " ".join(parts) or "delay 200ms"
    cmd = f"tc qdisc replace dev {ETH} root netem {spec}"
    _docker().containers.get(target).exec_run(cmd, privileged=True)
    return f"netem on {target}: {spec}"


def clear_netem(target: str) -> str:
    _docker().containers.get(target).exec_run(
        f"tc qdisc del dev {ETH} root", privileged=True
    )
    return f"cleared netem on {target}"


def qos_mismatch(target: str, fault_type: str, topic: str) -> str:
    """Publish a FaultCmd so the target node recreates its writer with a
    deliberately incompatible QoS."""
    from common.dds import control_qos, make_participant, make_topic, make_writer
    from common.topics import FaultCmd

    participant = make_participant()
    topic_entity = make_topic(participant, "FaultCmd", FaultCmd)
    writer = make_writer(participant, topic_entity, control_qos())
    writer.write(
        FaultCmd(
            target=target,
            fault_type=fault_type,
            params=json.dumps({"topic": topic}),
        )
    )
    # Allow reliable delivery to the matched reader before exiting.
    time.sleep(2.0)
    return f"FaultCmd {fault_type} -> {target} ({topic})"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GBAD/IAMD fault injector")
    parser.add_argument("--target", required=True, help="container/node id")
    parser.add_argument(
        "--fault",
        required=True,
        choices=[
            "crash",
            "hang",
            "resume",
            "netem",
            "clear_netem",
            "qos_reliability",
            "qos_durability",
        ],
    )
    parser.add_argument("--topic", default="Track", help="topic for QoS faults")
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--loss-pct", type=int, default=0)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.fault == "crash":
        result = crash(args.target)
    elif args.fault == "hang":
        result = hang(args.target)
    elif args.fault == "resume":
        result = resume(args.target)
    elif args.fault == "netem":
        result = netem(args.target, args.delay_ms, args.loss_pct)
    elif args.fault == "clear_netem":
        result = clear_netem(args.target)
    else:  # qos_reliability | qos_durability
        result = qos_mismatch(args.target, args.fault, args.topic)
    print(result)


if __name__ == "__main__":
    main()
