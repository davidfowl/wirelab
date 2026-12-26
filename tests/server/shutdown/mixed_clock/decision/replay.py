"""Check the observed decision, task sample and report independently."""
import argparse
from collections import Counter
import json
import subprocess
from functools import cache
from pathlib import Path

from .capture import HOLDS, THIRD, FIELDS
from ..contended import TICK_MS
from ..load_results import exact_reads
from ..replay import BODY, MISMATCH, SECOND, check, ordered, require
from ..stop_results import failed

# TaskStatus for the pending promise returned by ValueTask.AsTask and its
# two terminal outcomes on this fixed-size .NET probe.
PENDING, SUCCESS, CANCELLED = 1, 5, 6


@cache
def allowed():
    # Third.exact proves this enumeration exhaustive for the joined trace.
    result = subprocess.run(["lean", "-DwarningAsError=true", "--run", str(Path(__file__).with_name("Third.lean"))],
                            text=True, capture_output=True, timeout=60, check=True)
    return frozenset(result.stdout.splitlines())


def bit(n):
    return type(n) is int and n in (0, 1)


def decision(row, key, d, both):
    writer = row["writers"][int(key) - 1]
    fields = set(FIELDS)
    if both:
        fields.add("cancelledAtCheck")
    require(d.keys() == fields and all(type(x) is int for x in d.values()), "decision fields")
    require(d["final"] in (SUCCESS, CANCELLED) and d["status"] in (PENDING, d["final"]),
            "task changed terminal result")
    flags = (writer["sent"], writer["written"], writer["cancelled"], d["passed"], d.get("cancelledAtCheck", 0))
    require(all(map(bit, flags)), "non-bit observation")
    reached = int(d["checking"] > 0)
    require((d["checking"] == d["checked"] == 0) or (reached and d["checked"] >= d["checking"]),
            "incomplete check timestamps")
    bits = (writer["sent"], reached, d["passed"], writer["written"])
    if key == "3":
        require("".join(map(str, bits)) in allowed(), "third writer violates joined rule")
        require(d["receipt"] == d["released"] == d["acknowledged"] == 0, "unexpected third lease")
    require(d["passed"] == writer["written"] == int(d["final"] == SUCCESS), "result disagrees with check")
    if writer["sent"]:
        ordered(writer["returning"], d["checking"], d["checked"], writer["observed"])
        ordered(d["checked"], row["reads"][key]["eof"])
        if both:
            require(writer["cancelled"] <= d["cancelledAtCheck"], "token became uncancelled")
        if writer["cancelled"] or d.get("cancelledAtCheck"):
            require(not d["passed"], "passed after observing cancellation")
    else:
        require(reached == d["passed"] == d.get("cancelledAtCheck", 0) == 0, "check after failed transport")
    if d["status"] == PENDING:
        ordered(d["start"], writer["observed"])
    else:
        ordered(d["checked"] or writer["returning"], d["end"])


def third_control(row, outcome):
    mode, d = row["hold"], row["third"]
    first, second, third = row["writers"]
    require(outcome == "order 3" and row["lines"][2][0] == "interrupted 1"
            and row["reads"]["3"]["bytes"] == BODY and third["sent"] == 1, "wrong third control")
    ordered(second["printing"], third["transport"], d["start"])
    ordered(first["printed"], third["printing"])
    if mode == "last":
        require(d["status"] == SUCCESS, "expected early completion")
        ordered(third["observed"], d["start"])
    else:
        require(d["status"] == PENDING, "expected pending third task")
        ordered(d["end"], third["observed"])
        ordered(first["printed"], third["observed"])
        if mode == "third-before":
            ordered(max(first["printed"], d["end"]), d["checking"])
            require(d["cancelledAtCheck"] and d["final"] == CANCELLED, "expected cancelled check")
        else:
            ordered(d["checked"], d["start"])
            # The post-check pause still owns the buffer. The worker
            # cannot retire the socket until both waits have finished.
            ordered(max(first["printed"], d["end"]), row["reads"]["3"]["eof"])
            require(d["final"] == SUCCESS, "expected third post-check success")


def classify(row):
    mode, clock, d = row["hold"], row["clock"], row["decision"]
    require(mode in HOLDS + THIRD and clock["frequency"] == SECOND, "unsupported trial")
    require(len(row["lines"]) >= 5 and row["lines"][4][0] == "stopped TimedOut 0", "missing stop")
    stop = row["lines"][4][1]
    a, b, c = row["writers"]
    ordered(row["start"], clock["arm"], clock["armed"], *(t for _, t in row["lines"]))
    ordered(clock["arm"] + SECOND - TICK_MS * 1_000_000, clock["callback"], d["start"], d["end"], stop)
    both = "third" in row
    decision(row, "2", d, both)
    if both:
        third = row["third"]
        ordered(d["end"], third["start"], third["end"], stop)
        decision(row, "3", third, True)

    if mode == "lease":
        # EOF and the mismatch have both been observed before the
        # acknowledgement that permits the public task to complete.
        ordered(d["checked"], d["released"], d["start"], d["end"], row["received"],
                d["acknowledged"], b["observed"])
        ordered(row["reads"]["2"]["eof"], row["received"], row["lines"][1][1])
        require(d["receipt"] == PENDING, "task already completed at acknowledgement")
    else:
        require("received" not in row and d["receipt"] == d["released"] == d["acknowledged"] == 0,
                "unexpected acknowledgement")

    error = row["verdict"].get("error")
    if not error:
        check(row)
        return "passed"
    outcome = failed(row, error)
    if mode == "none":
        return outcome

    if mode in ("third-before", "third-after", "last"):
        require(both, "missing third decision")
        third_control(row, outcome)
        return mode

    # These controls intentionally fail the portable schedule. They are
    # witnesses only if the same full reply and first line were observed.
    require(error == MISMATCH and outcome == "order 2" and set(row["reads"]) == {"2"}
            and row["reads"]["2"]["bytes"] == BODY and b["sent"] == 1, "wrong control")
    ordered(c["printed"], min(a["printing"], b["printing"]))
    ordered(b["transport"], d["start"])
    if mode == "report":
        require(d["status"] == SUCCESS, "task not complete before sample")
        ordered(b["observed"], d["start"])
    else:
        require(d["status"] == PENDING, "task not pending at sample")
        ordered(d["end"], b["observed"])
        if mode == "check":
            # Decision.Sampled is signalled after the last task sample.
            ordered(row.get("third", d)["end"], b["returning"], d["checking"])
            require(b["cancelled"] == 1 and d["final"] == CANCELLED, "expected check failure")
        else:
            ordered(d["checked"], d["start"])
            if mode == "commit":
                sample_end = row.get("third", d)["end"]
                ordered(sample_end, min(b["observed"], row["reads"]["2"]["eof"]))
            require(d["final"] == SUCCESS, "expected post-check success")
    return mode


def controls(rows, *, third=False):
    modes = THIRD if third else HOLDS
    require(len(rows) > 0 and len(rows) % len(modes) == 0, "incomplete controls")
    previous = 0
    for i, row in enumerate(rows):
        block, pos = divmod(i, len(modes))
        mode = (modes if block % 2 == 0 else modes[::-1])[pos]
        if third:
            require("third" in row, "missing third decision")
        require(row["hold"] == mode and row["start"] > previous, "wrong trial order")
        require(classify(row) == ("passed" if mode == "none" else mode), "unexpected control outcome")
        previous = row["lines"][-1][1]
    return Counter(r["hold"] for r in rows)


def native(rows, stops=4, *, third=False):
    """Replay compiler overlap independently from the portable verdict."""
    require(len(rows) == stops > 0, "incomplete native series")
    last = None
    outcomes = []
    for row in rows:
        if third:
            require("third" in row, "missing third decision")
        require(row["hold"] == "none", "control in unforced run")
        outcome = classify(row)
        outcomes.append(outcome)
        origin = row["portable"]["2"]["origin"]
        start = round(origin * SECOND)
        ordered(row["begin"], start, row["start"], row["lines"][-1][1], row["end"])
        if last:
            ordered(last["end"], row["begin"])
        jobs = {"blood", "rattle"}
        before, after = row["before"], row["after"]
        require(before.keys() == after.keys() == jobs, "missing compiler")
        require(row["client"].keys() == row["reads"].keys() - {"1"} and
                row["portable"].keys() == row["reads"].keys(), "missing reader")
        previous = before
        for key in sorted(row["client"]):
            stamp = row["portable"][key]
            a, b = row["client"][key]
            read = row["reads"][key]
            require(stamp["origin"] == origin and len(stamp["stamps"]) == 2, "bad read clock")
            resume, eof = [round(t * SECOND) for t in stamp["stamps"]]
            ordered(read["resume"], a[0], resume, read["first"], read["last"], read["eof"],
                    eof, b[0], row["lines"][int(key)-1][1])
            require(all(0 <= a[j] <= b[j] for j in (1, 2)), "scheduler counters")
            require(stamp["before"].keys() == stamp["after"].keys() == jobs, "missing ticks")
            for name in jobs:
                lo, hi = stamp["before"][name], stamp["after"][name]
                require(all(type(t) is int for t in (lo, hi, before[name], after[name]))
                        and (last["after"][name] if last else 0) <= previous[name] <= lo < hi <= after[name],
                        "no compiler progress around read")
            previous = stamp["after"]
        if outcome == "passed":
            exact_reads(dict(row, traced=True), row["start"], [
                (row["verdict"]["stop_ms"], row["lines"][4][1], row["reads"]["1"]["resume"])])
        elif "observation" in row:
            obs = row["observation"]
            sample = row["portable"][str(obs["writer"])]["stamps"][1]
            require(round((sample - origin) * 1000, 1) == obs["eof_ms"], "wrong failed EOF")
        last = row
    return outcomes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("controls.jsonl"))
    parser.add_argument("--native", type=int, metavar="STOPS")
    parser.add_argument("--third", action="store_true", help="require both writer decisions")
    args = parser.parse_args()
    rows = list(map(json.loads, args.path.read_text().splitlines()))
    print(dict(controls(rows, third=args.third)) if args.native is None else native(rows, args.native, third=args.third))
