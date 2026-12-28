"""Compare observed byte balances to three minimum idle durations."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[5]
STEPS = ("drained", "first", "middle", "last", "resumed", "occupied", "recovered")
TARGETS = (("first_due", 1), ("middle_due", 5), ("last_due", 15))


def render(rows):
    lines = []
    for index, row in enumerate(rows, 1):
        lines.extend((f'trace "idle {index}"', "  from scenario 1 seed 0", "  expect holds"))
        # Only the due marks are calculated. Keep late observations unchanged.
        events = [(name, 8 * (16 << 20), seconds * 10**9) for name, seconds in TARGETS]
        previous = -1
        for name, free, ns in row["idle"]:
            if (name not in STEPS or type(free) is not int or type(ns) is not int or ns < 0
                    or ns < previous or (name == "drained" and ns != 0)):
                raise ValueError("expected ordered nanosecond samples from drain")
            if ns == previous and STEPS.index(name) <= STEPS.index(events[-1][0]):
                raise ValueError("out of order at tied timestamp")
            events.append((name, free, ns))
            previous = ns
        lines.extend(f"  {name}({free}) {ns}" for name, free, ns in sorted(events, key=lambda e: e[2]))
    return "\n".join(lines) + "\n"


def judge(text):
    expected = text.count('trace "')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "idle.trace"
        path.write_text(text)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/upload_idle.vigil",
                                 path, "--unit", "ns"], capture_output=True, text=True, timeout=60)
    if (not expected or result.returncode or "not judged" in result.stdout
            or result.stdout.count("every property holds") != expected):
        raise ValueError(result.stdout + result.stderr)
    print(expected, "idle intervals matched Vigil")
