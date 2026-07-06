# Created by: Mustafa Can Caliskan, Jun 2026
# Description: End-to-end integration test. Runs the in-process loop demo in an
#              isolated subprocess (its own DDS domain) and asserts the closed
#              loop heals a Class-B QoS mismatch. Skipped where cyclonedds is
#              unavailable; marked slow because it spins up the real stack.

import subprocess
import sys

import pytest

pytest.importorskip("cyclonedds")


@pytest.mark.slow
def test_qos_mismatch_is_auto_remediated():
    proc = subprocess.run(
        [sys.executable, "-m", "demo.loop_demo"],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, f"loop did not heal:\n{proc.stdout}\n{proc.stderr}"
    assert '"event": "remediated"' in proc.stdout
    assert '"healed": true' in proc.stdout
