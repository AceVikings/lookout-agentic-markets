"""Fixed entry point executed inside the isolated agent container."""

import json
import sys


def main():
    observation = json.loads(sys.stdin.read(8192))
    rate = observation["rate_bps"]
    threshold = observation["threshold_bps"]
    matched = rate >= threshold
    print(json.dumps({
        "kind": "opportunity" if matched else "no_match",
        "market": "HBAR lending",
        "rate_bps": rate,
        "threshold_bps": threshold,
        "source": observation["source"],
    }))


if __name__ == "__main__":
    main()
