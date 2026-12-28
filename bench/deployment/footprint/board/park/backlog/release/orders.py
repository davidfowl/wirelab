"""Replay the observed warmup release without rounding or clipping delays."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[7]
TARGET = 3_000_000_000


def render(groups):
    lines = []
    for index, g in enumerate(groups, 1):
        dial, permit, release = g["dial_ns"], g["permit_ns"], g["released_ns"]
        if any(type(t) is not int or t < 0 for t in (dial, permit, release)):
            raise ValueError("expected nanoseconds from the start of dialing")
        peers = len(g["dials"])
        scenario = 4 if dial > TARGET else 3 if permit == TARGET else 2 if permit > TARGET else 1
        lines.extend((f'trace "warmup {index}"', f"  from scenario {scenario} seed 0", "  expect holds"))
        # Only the target is synthetic. Stable sorting orders tied prerequisites
        # before release without moving an early release to a later instant.
        events = [(0, "origin"), (dial, "connected"), (permit, "permit"),
                  (TARGET, "target"), (release, "release")]
        lines.extend(f"  {name}({peers}) {t}" for t, name in sorted(events, key=lambda pair: pair[0]))
    return "\n".join(lines) + "\n"


def judge(text):
    expected = text.count('trace "')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "release.trace"
        path.write_text(text)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/dial_release.vigil",
                                 path, "--unit", "ns"], capture_output=True, text=True, timeout=60)
    if (not expected or result.returncode or "not judged" in result.stdout
            or result.stdout.count("every property holds") != expected):
        raise ValueError(result.stdout + result.stderr)
    print(expected, "warmup releases matched Vigil")
