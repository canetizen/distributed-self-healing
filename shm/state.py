# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Shared health state for the SHM control plane (the 'K' in MAPE-K).
#              Tracks the last time each node was seen (heartbeat liveliness) and
#              the last time each topic reported an incompatible-QoS event, so the
#              detector and verifier can reason about faults and recovery.

from __future__ import annotations

import threading
import time


class HealthState:
    """Thread-safe store of recent health observations."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_seen: dict[str, float] = {}
        self._last_incompatible: dict[str, float] = {}

    # --- liveliness ---------------------------------------------------- #
    def mark_seen(self, node_id: str) -> None:
        with self._lock:
            self._last_seen[node_id] = time.monotonic()

    def known_nodes(self) -> list[str]:
        with self._lock:
            return list(self._last_seen)

    def seen_within(self, node_id: str, window_s: float) -> bool:
        with self._lock:
            ts = self._last_seen.get(node_id)
        return ts is not None and (time.monotonic() - ts) <= window_s

    def age(self, node_id: str) -> float | None:
        with self._lock:
            ts = self._last_seen.get(node_id)
        return None if ts is None else time.monotonic() - ts

    # --- QoS incompatibility ------------------------------------------- #
    def mark_incompatible(self, topic: str) -> None:
        with self._lock:
            self._last_incompatible[topic] = time.monotonic()

    def incompatible_since(self, topic: str, marker: float) -> bool:
        """True if an incompatible event for topic occurred at/after marker."""
        with self._lock:
            ts = self._last_incompatible.get(topic)
        return ts is not None and ts >= marker
