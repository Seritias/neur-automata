"""Fetch a pinned official Neuro SDK revision and install its Randy simulator."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / ".research/neuro-sdk"
REVISION = "3957516556cf2185b3bdc21f1d3d6660e54186aa"


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd or ROOT, check=True)


if __name__ == "__main__":
    SDK.parent.mkdir(exist_ok=True)
    if not SDK.exists():
        run("git", "clone", "https://github.com/VedalAI/neuro-sdk", str(SDK))
        run("git", "checkout", "--detach", REVISION, cwd=SDK)
    current = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SDK, text=True).strip()
    if current != REVISION:
        # Never reset an existing checkout with unknown local work.
        raise SystemExit(
            f"SDK checkout is {current}; expected {REVISION}. Use a separate checkout."
        )
    run("npm", "install", "--ignore-scripts", "--no-audit", "--no-fund", cwd=SDK / "Randy")
    print("Official Randy ready. Run python scripts/smoke_randy.py")
