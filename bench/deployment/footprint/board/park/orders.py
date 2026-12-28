"""Judge the supervisor's observations in their recorded order."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

MODEL = Path("spec/vigil/park.vigil")
ARMS = ("watch", "net", "watchSteps", "netSteps")


def render(rows):
    missing = {(batch, arm) for batch in range(1, 5) for arm in ARMS}
    lines = []
    for row in rows:
        batch, arm = row["batch"], row["arm"]
        if type(batch) is not int or (batch, arm) not in missing or len(row["cycles"]) != 3:
            raise ValueError("missing, duplicate or unexpected cohort")
        missing.remove((batch, arm))
        scenario = 2 if arm.endswith("Steps") else 1
        for group, cycle in enumerate(row["cycles"], 1):
            lines.extend((f'trace "{arm} batch {batch} group {group}"',
                          f"  from scenario {scenario} seed 0", "  expect holds"))
            for tick, (name, size) in enumerate(cycle["marks"]):
                if not name.isalpha() or type(size) is not int:
                    raise ValueError("invalid observation")
                lines.append(f"  {name}({size}) {tick}")
    if missing:
        raise ValueError("incomplete observation schedule")
    return "\n".join(lines) + "\n"


def judge(text):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "park.trace"
        path.write_text(text)
        result = subprocess.run(["vigil/bin/vigil", "judge", MODEL, path, "--unit", "ms"],
                                text=True, capture_output=True, timeout=60)
        if result.returncode or result.stdout.count("every property holds") != 48 or "not judged" in result.stdout:
            raise ValueError(result.stdout + result.stderr)
    print("48 supervisor observations matched Vigil")
