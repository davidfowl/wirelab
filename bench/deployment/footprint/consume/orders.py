"""Judge each wave under its recorded endpoint mode and body size."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[4]
SIZES = (1 << 20, 16 << 20)
MODES = ("buffered", "streaming")
ARITY = dict(initial=1, admitted=2, held=1, refused=2, health=2, completed=1, returned=1)


def render(rows):
    lines = []
    for launch, row in enumerate(rows, 1):
        mode, size = row["mode"], row["size"]
        if type(size) is not int or not row["waves"]:
            raise ValueError("expected a body size and observed waves")
        scenario = 1 + MODES.index(mode) * len(SIZES) + SIZES.index(size)
        for wave, group in enumerate(row["waves"], 1):
            if type(group["size"]) is not int or group["size"] != size:
                raise ValueError("size changed within a launch")
            lines.extend((f'trace "{mode} {size} launch {launch} wave {wave}"',
                          f"  from scenario {scenario} seed 0", "  expect holds"))
            for tick, (name, *args) in enumerate(group["marks"]):
                if ARITY.get(name) != len(args) or any(type(arg) is not int for arg in args):
                    raise ValueError("unknown credit observation")
                lines.append(f"  {name}({', '.join(map(str, args))}) {tick}")
    return "\n".join(lines) + "\n"


def verify(rows):
    text = render(rows)
    expected = text.count('trace "')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "consume.trace"
        path.write_text(text)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/consume.vigil",
                                 path, "--unit", "ms"], capture_output=True, text=True, timeout=60)
    if (not expected or result.returncode or "not judged" in result.stdout
            or result.stdout.count("every property holds") != expected):
        raise ValueError(result.stdout + result.stderr)
    print(expected, "endpoint waves matched Vigil")
