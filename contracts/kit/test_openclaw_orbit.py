"""Run the Orbit channel contract checks with an OpenClaw runtime double."""

import subprocess
from pathlib import Path


def test_openclaw_channel_with_runtime_double():
    tests = Path(__file__).resolve().parents[2] / "integrations/openclaw/tests/channel.test.mjs"
    result = subprocess.run(
        ["node", "--no-warnings", "--test", str(tests)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
