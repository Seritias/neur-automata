"""Verify native-to-Python transport without connecting to Neuro or executing controls."""

import argparse
import asyncio
import json
from pathlib import Path

from niero.gateway import Gateway


async def probe(args):
    gateway = Gateway(args.port)
    await gateway.start()
    observed = {}
    try:
        async with asyncio.timeout(args.timeout):
            while len(observed) < 10:
                snapshot = gateway.fresh
                if snapshot is not None and snapshot.source == "native":
                    observed[(snapshot.session, snapshot.seq)] = snapshot.model_dump()
                await asyncio.sleep(0.1)
        result = {
            "status": "native snapshots received",
            "proves": "DLL-to-bridge transport and snapshot validation only",
            "snapshot_count": len(observed),
            "latest": list(observed.values())[-1],
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    finally:
        await gateway.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9877)
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--output", type=Path, default=Path("artifacts/native/probe.json"))
    args = parser.parse_args()
    try:
        asyncio.run(probe(args))
    except TimeoutError:
        parser.exit(
            1, "No complete native observation run. Check the DLL log and game launch option.\n"
        )
