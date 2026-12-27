"""Check the complete qualification attempt, including unsuccessful warmups and reruns."""
from pathlib import Path
import sys

from ..capture import schedule, WINDOW
from ..replay import (MS, burst_result, check_run, controls, passed, read, require,
                      socket_checks, verify, watcher)

HERE = Path(__file__).parent
BUILDS = {
    "joint": "ed61d9865b5faeaf9d55612a3f59db6baffbd95f862ce6878826906334b84ee6",
    "plain": "81a2e8ee28d7f5ccdf954de8ce8285ac9c505c41c9176d46f1087b8594d6e1ca",
}


def audit(row, point, builds):
    policy = point[-1]
    require(row["sha256"] == builds[policy], "different program")
    if point[0] == "shift":
        require((row["case"], row["name"]) == point, "wrong return wave")
        if "error" in row:
            require(not row["passed"], "erased error")
            return [row["error"]]
        try:
            socket_checks(row)
        except ValueError as error:
            if str(error) == "missing or unordered clock" and row["sent_ns"] > row["target_ns"]:
                return ["late setup"]
            raise
        watcher(row, [])
        return [] if row["passed"] else ["late admission or lost reuse"]
    if "error" in row:
        reason = verify(row, point, builds)
        require(0 < row["client_ns"] <= row["elapsed_ns"] and
                not any(k in row for k in ("closed", "reused", "server_ns")), "wrong failed setup")
        return [reason]
    # Keep the wait-only arm's excess and out-of-order closes visible.
    # The original dispatch checker also inspects each held prefix.
    if policy == "plain":
        return burst_result(row, point, builds)
    missed = verify(row, point, builds)
    return ["admission deadline"] if missed else []


def series(path, name, builds):
    failures = []
    for row, point in zip(read(path/f"{name}.jsonl"), schedule(name == "repeat"), strict=True):
        problems = audit(row, point, builds)
        if problems:
            failures.append((name, *point, *problems))
        if "error" in row:
            print(name, *point, "aborted after ms", round(row["elapsed_ns"]/MS, 3))
        elif point[0] == "shift":
            print(name, *point, row["passed"], round(row["duration_ms"], 3))
        else:
            stamps = row["stamps"]
            times = [end-start for start, _, end in stamps]
            print(name, *point, "closed", len(row["closed"]), "reused", row["reused"],
                  "late", [i for i, t in enumerate(times) if t >= WINDOW],
                  "last send ms", round(stamps[-1][1]/MS, 3), "worst ms", round(max(times)/MS, 3),
                  "server ms", round(row["server_ns"]/MS, 3), "driver ms", round(row["client_ns"]/MS, 3))
    return failures


def original(path, name, builds):
    failures = []
    for row, point in zip(read(path/f"{name}.jsonl"), controls.schedule("joint"), strict=True):
        check_run(row, point, builds)
        case = row["case"]
        if not passed(case, row):
            failures.append((name, *point, row.get("error")))
        if case == "cost":
            print(name, case, row["block"], row["lost"], row["noticed"], row["admission"])
        if case == "split":
            print(name, case, row["block"], row["waiter_ms"])
    return failures


def review(path):
    builds = BUILDS.copy()
    failures = []
    for name in ("first", "repeat", "isolated"):
        failures.extend(series(path, name, builds))
    failures.extend(original(path, "controls", builds))
    return failures


if __name__ == "__main__":
    failed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in failed:
        print("FAIL", *failure)
    sys.exit(int(bool(failed)))
