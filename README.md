# distributed-self-healing

**A self-healing DDS tactical backbone for Ground-Based Air Defence (GBAD/IAMD)
command-and-control.**

This project is a reproducible testbed that closes the loop between *observing* a
distributed real-time system and *acting* on it: it detects faults, performs
root-cause analysis, and **automatically remediates** — both classic node
failures and the silent DDS QoS mismatches that plague real DDS integrations.

---

## Purpose

Monitoring and root-cause analysis are common; the missing piece in most systems
is the **actuator** — the part that *takes action* once a root cause is known.
distributed-self-healing builds that missing half as a full **MAPE-K** control loop
(Monitor → Analyze → Plan → Execute over a shared Knowledge store) and proves it
on a realistic air-defence command-and-control data backbone, where DDS is the
de-facto messaging standard and a silently dropped track is a safety issue, not a
log line.

## Method

A closed control loop runs on a dedicated **System Health Management (SHM)** node:

1. **Monitor** — event-driven push DDS status: heartbeat liveliness plus the
   nodes self-reporting QoS/data-plane anomalies (incompatible-QoS, sample-lost,
   missed-deadline) as they happen. OpenTelemetry metrics still flow to
   VictoriaMetrics, but for observability — detection does not poll them.
2. **Analyze** — rule-based root-cause analysis maps a signal to a cause and a
   remediation *intent*.
3. **Plan/Execute** — a **hybrid actuator** dispatches the intent to either a
   ready **Ansible playbook** (infrastructure faults) or the in-process **DDS
   command** path (QoS renegotiation), separating *what* from *how*.
4. **Verify** — the loop confirms the fault actually healed; nothing is
   considered done until the signal returns to normal.

Everything is correlated end-to-end by a single `trace_id` and written to an
append-only audit trail.

## Topology

| Node | Role | Produces / Consumes |
|------|------|---------------------|
| `node1` Sensor   | Radar/sensor track producer                | `Track` |
| `node2` C2/TEWA  | Air picture & threat evaluation/assignment | `Track` → `AirPicture`, `ThreatEval` |
| `node3` Effector | Fire-control / effector console            | `ThreatEval` → `EngagementCmd` |
| `node4` SHM      | System Health Management (the control loop) | health topics + OTel Collector + actuator |

```
 node1 Sensor ──Track──▶ node2 C2/TEWA ──ThreatEval──▶ node3 Effector
      │                       │                              │
      └──────────── DDS pub/sub + QoS status ───────────────┘
                              │                    │ OTLP (observability)
   heartbeat / anomaly DDS    │                    ▼
                              ▼            OTel Collector ─▶ VictoriaMetrics
        node4 SHM:  Detector ─▶ RCA ─▶ Actuator ─▶ Verifier ─▶ Audit
                                         ├─ Ansible playbooks (infra faults)
                                         └─ DDS ActionCmd     (QoS recreate)
```

Discovery is unicast over a user-defined bridge with **static IPs** (DDS multicast
is unreliable on Docker bridges, and unresolved peer *hostnames* crash Cyclone at
startup — static IPs are race-free).

## Technologies

- **Eclipse Cyclone DDS** — real-time pub/sub + QoS status (liveliness, deadline,
  request-offered incompatibility).
- **OpenTelemetry** — auto-instrumentation + hand-written scenario metrics
  (`dds.qos.incompatible`, `dds.liveliness.state`, `c2.track.*`).
- **VictoriaMetrics** — observability metric store (dashboards / ad-hoc
  MetricsQL); the control loop itself is DDS-event-driven, not metric-polled.
- **Ansible** (`community.docker`) — idempotent, inventory-driven remediation
  playbooks with `--check` dry-run support.
- **Docker / Docker Compose** — the runtime; one image for all roles.
- **Python 3.11**, `uv`, `ruff`, `black`, `pytest`.

## Fault classes

- **Class A — infrastructure:** node crash (and latent hang / network-degrade
  injectors). Detected via DDS heartbeat liveliness / data-plane status and
  remediated via Ansible playbooks ([playbooks/](playbooks/)).
- **Class B — DDS QoS mismatches (silent failures):** Reliability and Durability.
  Remediated by **recreating** the offending writer with a compatible QoS
  (QoS is immutable; renegotiation = recreate) over the DDS `ActionCmd` path.

## Run commands

Everything is driven through the `Makefile` (`make help` lists targets):

```bash
make install        # uv venv + deps + dev tooling
make demo           # Docker-free, in-process proof of the loop (no stack needed)
make test           # unit + DDS smoke + end-to-end tests
make lint fmt       # ruff + black

make up             # build & start node1-4 + collector + VictoriaMetrics
make campaign       # hands-off: inject every scenario, print a pass/fail report
make audit          # follow the closed-loop audit trail (host-mounted ./logs)
make down           # tear down
```

Single, manual faults (each ensures the stack is up first):

```bash
make crash             # Class-A: kill the sensor -> liveliness lost -> restart playbook
make qos-reliability   # Class-B: reliability mismatch -> recreate writer
make qos-durability    # Class-B: durability mismatch -> recreate writer
```

## Campaign steps

`make campaign` runs the experiment end to end with no manual steps:

1. Brings the stack up and waits for DDS discovery to settle.
2. Starts a DDS observer that subscribes to the SHM `ActionResult` stream.
3. Injects each scenario on a timeline (reproducibly, over the `FaultCmd` topic
   or the Docker API): `qos_reliability` → `qos_durability` → `crash`.
4. For each, measures detect-to-heal latency from the `ActionResult` stream,
   matching each heal to its own remediation signature (so a late-arriving result
   is never miscredited to the next scenario).
5. Prints a pass/fail report and exits non-zero if any scenario did not heal.

## Results

`make campaign` on the real Docker stack — **every scenario heals, consistently
(3/3 across repeated runs, exit 0)**. Each chain is correlated under a single
`trace_id`:

```
SCENARIO          RESULT  LATENCY   DETAIL
------------------------------------------------------------------------
qos_reliability   PASS       4.0s   QoS renegotiated; Track stable
qos_durability    PASS       2.0s   QoS renegotiated; Track stable
crash             PASS       9.1s   node1 heartbeating again
------------------------------------------------------------------------
3/3 scenarios healed
```

- **Class B — QoS reliability** — BEST_EFFORT writer vs reliable reader fires
  `requested/offered_incompatible_qos`; remediated by recreating the producer's
  writer with a compatible contract; verified by a sustained quiet window.
- **Class B — QoS durability** — VOLATILE writer vs transient-local reader; same
  DDS detect → recreate → verify path. (The `(cause, target)` cooldown is now
  cleared on a confirmed heal, so this scenario is no longer suppressed by the
  reliability heal that immediately precedes it.)
- **Class A — crash** — heartbeat liveliness timeout → `restart_node.yml` playbook
  (`community.docker`) → verified by the node heartbeating again.
- Quality gates: **ruff clean, `16/16` tests green** — 13 pure-logic unit tests
  plus a DDS smoke test and a subprocess end-to-end test that drives the whole
  loop in an isolated DDS domain (`make test` runs them under the project venv, so
  the DDS tests execute rather than skip).
