"""Build ordinary and instrumented copies of the same Blood example."""
import argparse
import hashlib
from pathlib import Path

from ..clock import probe

ROOT = Path(__file__).resolve().parents[5]
POLICIES = ("current", "window", "long")
KINDS = ("plain", "probe")


def policy(source, name, traced):
    if name == "current":
        return source
    if name == "window":
        # Retain one second when progress is recent. After it ages out,
        # reserve 300 ms of the admission target for polling and service.
        expression = """if moved >= mine && patience(moved, now) == CROWD_INTERVAL_NS {
        700000000
    } else { patience(moved, now) }"""
    elif name == "long":
        expression = "if moved >= mine { QUIET_NS } else { patience(moved, now) }"
    else:
        raise ValueError(name)
    # In a probe, instrument_idle has already loaded moved for the trace.
    load = "" if traced else "let moved = listener.moved.load(.SeqCst)\n    "
    operand = "moved" if traced else "listener.moved.load(.SeqCst)"
    return probe.change(source, f"if now - mine < patience({operand}, now) || !is_full(listener)",
                        f"{load}let threshold = {expression}\n    if now - mine < threshold || !is_full(listener)")


def build(work, name, kind):
    dest = work / name / kind
    probe.prepare(dest, ROOT)
    traced = kind == "probe"
    if traced:
        probe.instrument(dest)
    path = dest / "src/blood/idle.blood"
    path.write_text(policy(path.read_text(), name, traced))
    binary = probe.compile_example(dest)
    print(name, kind, hashlib.sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--policy", choices=POLICIES, nargs="+", default=POLICIES)
    parser.add_argument("--kind", choices=KINDS, nargs="+", default=KINDS)
    args = parser.parse_args()
    for name in args.policy:
        for kind in args.kind:
            build(args.work, name, kind)
