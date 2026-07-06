# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Thin Cyclone DDS helpers shared across the testbed: a domain
#              participant factory, named QoS presets built from the RxO rules,
#              and convenience constructors for readers/writers with status
#              listeners attached. Centralising QoS here keeps the
#              request-offered contracts explicit and in one place.

from __future__ import annotations

import os

from cyclonedds.core import Listener, Policy, Qos
from cyclonedds.domain import DomainParticipant
from cyclonedds.pub import DataWriter
from cyclonedds.sub import DataReader
from cyclonedds.topic import Topic
from cyclonedds.util import duration

DEFAULT_DOMAIN_ID = int(os.environ.get("DDS_DOMAIN_ID", "0"))

# Lease/deadline windows kept short so crash and stall detection fire quickly
# during the demo while staying well above scheduling jitter.
LIVELINESS_LEASE_S = 2.0
HEARTBEAT_DEADLINE_S = 3.0


def make_participant(domain_id: int = DEFAULT_DOMAIN_ID) -> DomainParticipant:
    """Create a domain participant. Discovery peers are configured out of band
    via the CYCLONEDDS_URI environment variable (unicast peers in Docker)."""
    return DomainParticipant(domain_id)


# --------------------------------------------------------------------------- #
# QoS presets
# --------------------------------------------------------------------------- #


def tactical_qos(reliable: bool = True, transient_local: bool = True) -> Qos:
    """QoS for tactical data flows (tracks, air picture, engagement).

    The compatible/correct contract is RELIABLE + TRANSIENT_LOCAL so that
    late-joining consumers receive current state and no sample is silently
    dropped. Passing ``reliable=False`` or ``transient_local=False`` is used by
    the fault injector to create deliberate Class-B QoS mismatches.
    """
    reliability = (
        Policy.Reliability.Reliable(max_blocking_time=duration(seconds=1))
        if reliable
        else Policy.Reliability.BestEffort
    )
    durability = (
        Policy.Durability.TransientLocal
        if transient_local
        else Policy.Durability.Volatile
    )
    return Qos(
        reliability,
        durability,
        Policy.History.KeepLast(16),
    )


def heartbeat_qos() -> Qos:
    """QoS for heartbeats: Liveliness + Deadline turn crash/stall detection into
    built-in DDS status callbacks."""
    return Qos(
        Policy.Reliability.Reliable(max_blocking_time=duration(seconds=1)),
        Policy.Liveliness.Automatic(
            lease_duration=duration(seconds=LIVELINESS_LEASE_S)
        ),
        Policy.Deadline(deadline=duration(seconds=HEARTBEAT_DEADLINE_S)),
        Policy.History.KeepLast(1),
    )


def control_qos(durable: bool = True) -> Qos:
    """QoS for health/control topics (anomaly, root cause, action, result).

    Reliable + TransientLocal so a node joining mid-flight still observes the
    latest control state and commands are never silently lost. Pass
    ``durable=False`` for a live-only reader (Volatile) that must not replay
    historical samples — e.g. a fault-campaign observer that would otherwise
    credit a previous run's healed result to the current scenario. A Volatile
    reader stays RxO-compatible with the TransientLocal writer."""
    durability = (
        Policy.Durability.TransientLocal if durable else Policy.Durability.Volatile
    )
    return Qos(
        Policy.Reliability.Reliable(max_blocking_time=duration(seconds=1)),
        durability,
        Policy.History.KeepLast(64),
    )


# --------------------------------------------------------------------------- #
# Reader/writer constructors
# --------------------------------------------------------------------------- #


def take_valid(reader: DataReader, n: int = 100) -> list:
    """Take up to n samples, dropping invalid ones (dispose/unregister
    notifications carry no usable data and lack the payload fields)."""
    return [
        sample
        for sample in reader.take(N=n)
        if getattr(sample, "sample_info", None) is not None
        and sample.sample_info.valid_data
    ]


def make_topic(participant: DomainParticipant, name: str, datatype) -> Topic:
    return Topic(participant, name, datatype)


def make_writer(
    participant: DomainParticipant,
    topic: Topic,
    qos: Qos,
    listener: Listener | None = None,
) -> DataWriter:
    return DataWriter(participant, topic, qos=qos, listener=listener)


def make_reader(
    participant: DomainParticipant,
    topic: Topic,
    qos: Qos,
    listener: Listener | None = None,
) -> DataReader:
    reader = DataReader(participant, topic, qos=qos, listener=listener)
    # The entity passed into on_data_available cannot always be resolved back to
    # this Python object, so bind the reader here for listeners to read from.
    if listener is not None:
        listener.reader = reader
    return reader
