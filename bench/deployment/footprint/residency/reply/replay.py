"""Send a measured exchange from each deadline group to Vigil."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .reduce import FIELDS, PERIOD, previous, require, state, verdict
from .report import ARCHIVE, check

TRACE = Path("spec/vigil/traces/reply_progress.trace")
MODEL = Path("spec/vigil/reply_progress.vigil")


def cases(row):
    for j, (args, bits, (_, _, _, witness)) in enumerate(check(row)):
        yield f"group {j}", args, bits, witness
    for j, (wave, item) in enumerate(row["reversals"]):
        args = (*row["origin"], (wave + 1) * PERIOD)
        yield f"reversal {j}", args, verdict(*args, item), item


def render(rows, examples=False):
    lines = ["-- Nanoseconds from the scheduled start. Each pair varies only the clock offset."]
    seen = set()
    for row in rows:
        for source, (lo, hi, deadline), bits, witness in cases(row):
            key = (source.startswith("reversal"), *map(state, bits))
            if examples and key in seen:
                continue
            seen.add(key)
            wave = deadline // PERIOD - 1
            due = deadline - PERIOD
            w, s, e, r, f = witness
            for bound, origin, outcome in zip(("low", "high"), (lo, hi), bits):
                missed = [name for name, ok in zip(FIELDS, outcome, strict=True) if not ok]
                expect = "violates " + ", ".join(missed) if missed else "holds"
                name = f'{row["batch"]} {row["arm"]} wave {wave} {source} {bound}'
                lines.extend(["", f'trace "{name}"', "  from scenario 1 seed 0", f"  expect {expect}"])
                marks = (("due", due), ("start", w), ("send", s - origin),
                         ("returned", e - origin), ("status", r), ("checked", f))
                for mark, t in sorted(marks, key=lambda p: p[1]):
                    lines.append(f"  {mark}(1) {t - due}")
    return "\n".join(lines) + "\n"


def replay(rows):
    require(TRACE.read_text() == render(rows, True), "changed examples")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "all.trace"
        path.write_text(render(rows))
        output = subprocess.check_output(["vigil/bin/vigil", "judge", MODEL, path, "--unit", "ns"],
                                         text=True, timeout=90)
    count = sum(line.startswith("ok   ") for line in output.splitlines())
    require(count == 2 * sum(len(r["reversals"]) + sum(map(len, r["groups"])) for r in rows)
            and "not judged" not in output, "missing judgments")
    print(count, "endpoint judgments matched Vigil")


if __name__ == "__main__":
    replay(previous.read(ARCHIVE))
