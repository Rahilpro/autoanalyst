"""Offline replay CLI for an approved frozen-sales sandbox capture."""

from __future__ import annotations

import argparse
import json

from autoanalyst.sandbox_diagnostics import replay_captured_code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", help="path to a private failed-code capture JSON")
    args = parser.parse_args()
    print(json.dumps(replay_captured_code(args.artifact), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
