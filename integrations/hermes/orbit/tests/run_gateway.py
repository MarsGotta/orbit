"""Start the real gateway bootstrap under the fixture's isolated profile."""

import asyncio
import os
from pathlib import Path

if __name__ == "__main__":
    home = Path(os.environ["HERMES_HOME"])
    if not (home / ".orbit-test-profile").is_file() or not home.is_relative_to("/tmp"):
        raise SystemExit("Expected an isolated Orbit fixture profile")
    from gateway.run import start_gateway

    asyncio.run(start_gateway(verbosity=int(os.environ.get("ORBIT_TEST_GATEWAY_VERBOSITY", "1"))))
