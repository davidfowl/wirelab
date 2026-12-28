"""Replay byte credits in observation order, one trace per upload wave."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[4]
SCENARIOS = {1 << 20: 1, 16 << 20: 2}
ARITY = dict(initial=1, admitted=2, held=1, refused=2, health=2, completed=1, returned=1)


def render(groups):
    lines = []
    for wave, group in enumerate(groups, 1):
        size = group["size"]
        if type(size) is not int or size not in SCENARIOS:
            raise ValueError("unknown upload size")
        lines.extend((f'trace "wave {wave} {size} bytes"',
                      f"  from scenario {SCENARIOS[size]} seed 0", "  expect holds"))
        for tick, (name, *args) in enumerate(group["marks"]):
            if ARITY.get(name) != len(args) or any(type(arg) is not int for arg in args):
                raise ValueError("unknown credit observation")
            lines.append(f"  {name}({', '.join(map(str, args))}) {tick}")
    return "\n".join(lines) + "\n"


def judge(text):
    expected = text.count('trace "')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "credit.trace"
        path.write_text(text)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/body_credit.vigil",
                                 path, "--unit", "ms"], capture_output=True, text=True, timeout=60)
    if (not expected or result.returncode or "not judged" in result.stdout
            or result.stdout.count("every property holds") != expected):
        raise ValueError(result.stdout + result.stderr)
    print(expected, "upload waves matched Vigil")
