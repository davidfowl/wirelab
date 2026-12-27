"""Bind the three private GC samples to the measured reader binaries."""
import argparse
import json
from pathlib import Path

from bench.deployment.heap.compare import builds
from bench.deployment.heap.report import reduce_watch, validate_watch


def mark(root):
    with (root / "before.json").open("x") as stream:
        json.dump(builds(root / "arms"), stream)


def reduce(root):
    before = json.loads((root / "before.json").read_text())
    if builds(root / "arms") != before:
        raise ValueError("reader build changed during collection")
    profiles = reduce_watch(root / "profiles")
    validate_watch(profiles)
    data = {k: dict(sample=profiles[k], library=v["jit/Http11.dll"],
                    app=v["jit/Store.dll"], client=v["active"]) for k, v in before.items()}
    with (root / "profiles.json").open("x") as stream:
        print(json.dumps(data, indent=2), file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("mark", "reduce"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    (mark if args.stage == "mark" else reduce)(args.root)
