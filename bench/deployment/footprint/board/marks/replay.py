"""Judge each GET still awaiting validation at both feasible clock endpoints."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .capture import pace, require

MODEL = Path("vigil/models/board_progress.vigil")
NAMES = ("input_seen", "dispatched", "submitted", "returned")


def traces(groups):
    period = pace.clocks.INTERVAL_NS
    for run, group in enumerate(groups, 1):
        width = min(high for _, high in group["offsets"])
        for wave, waiting in enumerate(group["waiting"], 1):
            for peer, (start, sent, checked, *marks) in enumerate(waiting, 1):
                for side, offset in (("low", 0), ("high", width)):
                    # Server-minus-client offset. A tie at a boundary counts
                    # as on time. Break timestamp ties in causal order.
                    events = [("due", -period), ("start", start), ("sent", sent)]
                    events.extend(zip(("filled", "dispatch", "write", "resumed"),
                                      (v - offset for v in marks), strict=True))
                    events.append(("checked", checked))
                    missed = [key for key, v in zip(NAMES, marks, strict=True) if v > offset]
                    missed.append("verified")
                    yield f'trace "run {run} wave {wave} waiting {peer} {side}"'
                    yield "  from scenario 1 seed 0"
                    yield "  expect violates " + ", ".join(missed)
                    for name, stamp in sorted(events, key=lambda entry: entry[1]):
                        yield f"  {name}(1) {stamp + period}"
                    yield ""


def judge(groups):
    expected = 2 * sum(len(w) for g in groups for w in g["waiting"])
    if not expected:
        print("No waiting GETs to judge")
        return
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "board.trace"
        path.write_text("\n".join(traces(groups)))
        output = subprocess.check_output(["vigil/bin/vigil", "judge", MODEL, path, "--unit", "ns"],
                                         text=True, timeout=120)
    require(sum(line.startswith("ok   ") for line in output.splitlines()) == expected
            and "not judged" not in output, "incomplete Vigil replay")
    print(expected, "endpoint judgments matched Vigil")
