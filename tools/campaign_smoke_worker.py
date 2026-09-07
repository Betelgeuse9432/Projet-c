from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--iterations", type=int, default=400_000)
    args = parser.parse_args()

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    seed_bytes = str(args.seed).encode("utf-8")
    digest = hashlib.sha256(seed_bytes).digest()
    started = time.perf_counter()
    for i in range(args.iterations):
        digest = hashlib.sha256(
            digest + seed_bytes + i.to_bytes(8, "little", signed=False)
        ).digest()
    elapsed = time.perf_counter() - started

    payload = {
        "seed": args.seed,
        "iterations": args.iterations,
        "elapsed_seconds": elapsed,
        "digest": digest.hex(),
    }
    (output / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
