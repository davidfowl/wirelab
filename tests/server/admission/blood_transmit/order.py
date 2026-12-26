"""Bound the last empty receive relative to one send attempt and its software TX."""
from pathlib import Path
import subprocess
import tempfile


def classify(attempt, lo, hi, selected, retired):
    if any(type(n) is not int or n < 0 for n in (attempt, lo, hi, selected, retired)):
        raise ValueError("expected unsigned nanoseconds")
    if not attempt <= lo <= hi or selected > retired:
        raise ValueError("invalid attempt, TX or receive bounds")
    if retired < attempt:
        return "before_attempt"
    if attempt < selected and retired < lo:
        return "between"
    if hi < selected:
        return "after_tx"
    return "unresolved"


def possible(previous, attempt, lo):
    if any(type(t) is not int for t in (previous, attempt, lo)) or not 0 <= previous <= attempt <= lo:
        raise ValueError("invalid ordinary loss times")
    earliest = previous + 100_000_000
    return earliest < attempt, max(earliest, attempt + 1) < lo


def prove(rows, ordinary=()):
    """Check the actual integers and Python label against the universal Lean theorem."""
    examples = []
    for row in rows:
        if len(row) != 5:
            raise ValueError("expected five timestamps")
        label = classify(*row)
        if label not in ("before_attempt", "between", "after_tx", "unresolved"):
            raise ValueError("unknown ordering")
        values = " ".join(map(str, row))
        examples.append(f"example : Valid {values} .{label} := "
                        f"BloodTx.checked {values} .{label} " + " ".join(["(by decide)"] * 4))
    count = len(examples)
    for times in ordinary:
        earlier, gap = possible(*times)
        previous, attempt, lo = times
        theorem = f"possibilities {previous} {attempt} {lo}"
        for name, result, part in ((f"Earlier {previous} {attempt}", earlier, 1),
                                   (f"InGap {previous} {attempt} {lo}", gap, 2)):
            goal = name if result else "¬ " + name
            examples.append(f"example : {goal} := by rw [({theorem}).{part}]; decide")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(__file__).with_name("Tx.lean").read_text()
        Path(tmp, "Replay.lean").write_text(source + "\nopen BloodTx\n" + "\n".join(examples) + "\n")
        result = subprocess.run(["lean", "Replay.lean"], cwd=tmp, timeout=120,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode or "sorry" in result.stdout or "'BloodTx.checked'" not in result.stdout:
            raise ValueError(result.stdout)
    return count
