"""Replay the unpaced driver's barrier on the original nanosecond clock."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[6]


def render(rows):
    lines = []
    for row in rows:
        if row["server"] not in ("stock", "repeat", "lazy") or any(
                type(row[key]) is not int for key in ("round", "cohort", "wall_ns")):
            raise ValueError("bad cohort metadata")
        lines.extend((f'trace "round {row["round"]} {row["server"]} cohort {row["cohort"]}"',
                      "  from scenario 1 seed 0", "  expect holds"))
        marks = []
        for wave, (start, span) in enumerate(zip(row["released_ns"], row["wave_ns"], strict=True), 1):
            if (type(start) is not int or type(span) is not int
                    or not 0 <= start < start + span <= row["wall_ns"]):
                raise ValueError("invalid wave clocks")
            marks.extend(((start, f"release({wave})"), (start + span, f"checked({wave})")))
        # Sort actual timestamps so an overlap reaches the judge as two
        # releases. At ties retain the driver's program order.
        lines.extend(f"  {name} {ns}" for ns, name in sorted(marks, key=lambda m: m[0]))
    return "\n".join(lines) + "\n"


def verify(rows):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "unpaced.trace"
        path.write_text(render(rows))
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/unpaced.vigil",
                                 path, "--unit", "ns"], capture_output=True, text=True, timeout=60)
    if (not rows or result.returncode or "not judged" in result.stdout
            or result.stdout.count("every property holds") != len(rows)):
        raise ValueError(result.stdout + result.stderr)
    print(len(rows), "unpaced cohorts matched Vigil")
