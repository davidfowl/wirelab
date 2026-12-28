"""Split the quiet and returning second-waiter tests at the retirement decision."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile

from bench.library import memory, process_clock
from tests.server.admission.handover.window.gap.identity.capture import listener, wave
from .public import PIN, hosts, require

MARKED = "74f0b409c6c701b1ce1a4e1e12ae813ca790479b98dda7ca9af176d7b12fcab7"


def order(reverse):
    sequence = [(str(n), delay, pin) for n in (1, 2, 4) for delay in (0, 950)
                for pin in ((MARKED, PIN) if delay else (PIN, MARKED))]
    return sequence[::-1] if reverse else sequence


def capture(path, plain, marked, reverse):
    with hosts(plain) as a, hosts(marked, MARKED) as b, path.open('x') as out:
        for watches, delay, pin in order(reverse):
            app = (a if pin == PIN else b)[watches]
            row = dict(watches=watches, delay_ms=delay, sha256=pin, starts=[], initial=[])
            with TemporaryFile() as log, listener(str(app), output=log) as (process, port):
                clock = process_clock(process.pid)
                cpu = clock()
                try:
                    wave(port, row)
                except (ValueError, AssertionError, OSError, RuntimeError) as error:
                    row["failure"] = repr(error)
                row["cpu_ns"] = clock() - cpu
                row["peak_kib"] = memory(process.pid, "status", "VmHWM")
                log.seek(0)
                row["marks"] = log.read().decode().splitlines()
            print(json.dumps(row), file=out, flush=True)
            print(watches, delay, pin[:6], row.get("duration_ms"), row["marks"], row.get("failure"), flush=True)


def assess(row, expected):
    watches, delay, pin = expected
    require((row["watches"], row["delay_ms"], row["sha256"]) == expected, "wrong capture order")
    require("failure" not in row and "reuse_error" not in row, "failed exchange")
    start, end = row["start_ns"], row["received_ns"]
    times = [x for pair in zip(row["starts"][:8], row["initial"], strict=True) for x in pair]
    times += [row["starts"][8], row["partial_ns"], row["first_ns"], start, row["connected_ns"],
              row["sent_ns"], end, row["resume_ns"], *row["checked"]]
    require(len(row["starts"]) == 10 and row["starts"][9] == start and len(row["checked"]) == 7
            and len(row["initial"]) == 8 and row["initial"][1] == row["initial_ns"]
            and all(type(t) is int and t > 0 for t in times) and times == sorted(times), "wave")
    require(row["cpu_ns"] > 0 and row["peak_kib"] > 0, "cost")
    elapsed = end - start
    passed = elapsed < 1_000_000_000
    require(row["waiter_ok"] is passed and row["duration_ms"] == elapsed / 1e9 * 1000, "deadline")
    if delay:
        target = row["initial_ns"] + delay * 1_000_000
        require(row["target_ns"] == target and row["announced"] is True
                and target <= row["reuse_send_ns"] <= row["reuse_sent_ns"]
                <= row["reuse_reply_ns"] <= row["resume_ns"], "return")
    else:
        require(end <= row["end_ns"] <= row["resume_ns"] and "reuse_reply_ns" not in row, "EOF")
    if pin == PIN:
        require(row["marks"] == [], "unexpected marks")
        return passed, None
    marks = [list(map(int, line.split())) for line in row["marks"]]
    for event, now, finish, stamp, key, epoch, moved, freed in marks:
        require(0 <= key < 8 and epoch > 0 and stamp <= moved <= start <= now <= finish
                and stamp + 925_000_000 <= now, "observation")
        require((event, freed) == (1, 0) or (event, freed) == (2, 1), "retirement")
    if delay:
        require(marks and all(m[0] == 1 for m in marks), "retired returning owner")
        return passed, None
    require([m[0] for m in marks] == [1, 2], "missing confirmation")
    first, second = marks
    require(first[3:7] == second[3:7] and first[1] + 50_000_000 <= second[1]
            and second[2] <= end, "changed identity or grace")
    return passed, (start, first[3], first[1], second[1], second[2], end)


def replay(path, reverse):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    parts = []
    misses = 0
    for row, expected in zip(rows, order(reverse), strict=True):
        passed, stamps = assess(row, expected)
        misses += not passed
        if stamps:
            parts.append((passed, stamps))
            start, stamp, notice, check, finish, end = stamps
            stages = (notice - stamp - 925_000_000, check - notice,
                      finish - check, end - finish, end - start)
            print(row["watches"], "quiet ms", *(round(t / 1e6, 3) for t in stages))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      Path(__file__).with_name("Decision.lean"),
                                      *[",".join(map(str, stamps)) for _, stamps in parts]], text=True)
    require(result.splitlines() == [str(ok).lower() for ok, _ in parts], "Lean verdicts")
    print(f"{misses}/{len(rows)} late")
    return int(bool(misses))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *[p.resolve() for p in args.capture], args.reverse)
    sys.exit(replay(args.path, args.reverse))
