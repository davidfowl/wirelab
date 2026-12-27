"""Match slot generations and exact polling brackets to the intended and actual sends."""
from pathlib import Path
import sys

from tests.server.admission.handover.clock.replay import ordered, require
from ...gap.identity.replay import clients
from ...watch.batch import controls
from ...watch.batch.replay import sockets
from . import bursts
from ...watch.replay import check_run, passed, read
from .capture import ARMS, CASES, schedule
from .boundary import lean, MS

HERE = Path(__file__).parent


def socket_checks(row):
    start, end = row["start"], row["start"] + row["elapsed_ns"]
    require(0 < row["client_ns"] <= row["elapsed_ns"] and row["server_ns"] > 0, "missing clock")
    if row["case"] == "no-move":
        ordered([start, row["oldest_ns"], row["start_ns"], row["received_ns"], row["end_ns"], end])
        require(row["passed"] and row["survivors"] == 7
                and row["received_ns"] - row["start_ns"] < 1000*MS, "no-progress control")
        return
    request, shift, hold = CASES[row["case"]]
    require((row["delay_ms"], row["pause_ms"], row["hold_ms"]) == (request, shift, hold), "changed plan")
    ordered([start, row["starts"][0], row["checked"][-1], end])
    if shift:
        ordered([row["pause_start_ns"] + shift*MS, row["starts"][8]])
    if request:
        require(row["target_ns"] == row["initial"][1] + request*MS, "wrong target")
        ordered([row["target_ns"], row["awake_ns"], row["awake_ns"] + hold*MS, row["reuse_send_ns"]])
        stopped = "reuse_reply_ns" in row
        last = row["reuse_reply_ns"] if stopped else row["reuse_failed_ns"]
        times = [row["reuse_send_ns"]]
        if "reuse_sent_ns" in row:
            times.append(row["reuse_sent_ns"])
        ordered([*times, last, row["resume_ns"]])
    ports = row["ports"]
    require(len(set(ports)) == len(ports) == 10, "ambiguous source port")
    clients(row)


def order(due, send, before, after):
    # Neither a successful local write nor the time of EOF dates
    # removal. A boundary tie cannot establish which happened first.
    if after < due:
        return 1
    if due < before and after < send:
        return 2
    return 0


def watcher(row, checks):
    events, name = row["events"], row["name"]
    if name not in ARMS:
        require(not events, "traced plain build")
        return "ordinary", None
    mode = ARMS[name]
    require(events and events[0] == ["M", mode], "wrong policy")
    admitted, active, workers, scans, retirement = {}, {}, {}, [], []
    previous = 1
    for kind, *data in events[1:]:
        if kind == "A":
            place, stamp, port, took = data
            ordered([previous, took, stamp])
            previous = stamp
            require(0 <= place < 8 and 0 < port < 65536 and port not in admitted, "invalid accept")
            if place in active:
                prior = active[place]
                if workers.get(prior):
                    ordered([workers[prior][-1], took])
            active[place] = port
            admitted[port] = place, stamp, took
        elif kind == "W":
            place, stamp, visit = data
            port = active[place]
            require(admitted[port][1] == stamp, "wrong visit generation")
            times = workers.setdefault(port, [])
            ordered([stamp, *times, visit])
            times.append(visit)
        elif kind == "N":
            policy, now, moved, since, permit = data
            require(policy == mode and permit in (0, 1), "wrong eligibility")
            quiet = 1000*MS if moved and now < moved + 100*MS else 100*MS
            ordered([since, since + quiet, now])
            checks.append(((0, mode, since, moved, now), 1-permit))
            scans.append((now, moved, since, permit))
        else:
            require(kind in ("S", "R"), "unknown action")
            place, stamp, since, moved, now, before, after = data
            port = active[place]
            require(admitted[port][1] == stamp, "wrong retirement generation")
            ordered([stamp, since, now, before, after])
            require(len(scans) >= 2 and scans[-1] == (now, moved, since, 1)
                    and scans[-2][3] and scans[-2][0] + 50*MS <= now, "missing second selection")
            if kind == "R":
                del active[place]
                retirement.append((port, before, after, moved))
                previous = after
    fresh = row["case"] == "no-move"
    ports = list(admitted)[1:] if fresh else row["ports"]
    require(len(ports) == (9 if fresh else 10) and set(ports) == set(list(admitted)[1:]), "wrong accepted set")
    ordered([next(iter(admitted.values()))[1], row["start"]])
    require(len({admitted[p][0] for p in ports[:8]}) == 8, "missing owner")
    for i, port in enumerate(ports):
        times = workers.get(port, [])
        require(len(times) == 1 or (i == 8 and not fresh and len(times) == 2), "missing or extra visit")
        if not fresh:
            ends = [*row["initial"], row["checked"][0], row["received_ns"]]
            ordered([row["starts"][i], admitted[port][1], *times, ends[i]])
    if fresh:
        ordered([row["start_ns"], admitted[ports[-1]][1], workers[ports[-1]][0], row["received_ns"]])
        require(not any(scan[1] for scan in scans), "unexpected movement")
    else:
        require(admitted[ports[0]][0] == admitted[ports[8]][0], "wrong partial place")
    oldest = ports[0 if fresh else 1]
    place, _, took = admitted[ports[-1]]
    require(admitted[oldest][0] == place, "wrong waiting place")
    if "reuse_reply_ns" in row:
        require(not retirement, "closed an owner despite reuse")
        if row["case"] == "shift" and name == "move":
            require(any(row["start_ns"] <= now <= row["reuse_send_ns"]
                        and row["partial_ns"] <= moved <= admitted[ports[8]][2] and
                        now - since >= 600*MS and now - moved < 400*MS and not permit
                        for now, moved, since, permit in scans), "no new veto observed")
        return "announced", None
    require(len(retirement) == 1 and retirement[0][0] == oldest, "wrong victim")
    _, before, after, moved = retirement[0]
    ordered([row["start_ns"], before, after, took])
    if not fresh:
        ordered([row["partial_ns"], moved, admitted[ports[8]][2]])
    interval = tuple(round((t-row["start_ns"])/MS, 3) for t in (before, after))
    if not row.get("delay_ms"):
        return "no attempt", interval
    target, send = row["target_ns"], row["reuse_send_ns"]
    answer = order(target, send, before, after)
    checks.append(((1, target, send, before, after), answer))
    return ("unresolved", "before target", "between target and send")[answer], interval


def burst_result(row, point, builds):
    block, slots, waiting, case, name = point
    require((row["block"], row["slots"], row["waiting"], row["case"], row["policy"]) == point,
            "wrong burst schedule")
    require(row["sha256"] == builds[name], "different burst executable")
    if "error" in row:
        return [row["error"]]
    issues = []
    try:
        sockets(row, slots, waiting)
    except ValueError as error:
        if str(error) not in ("admission deadline", "wrong set of closed clients"):
            raise
        # The original checker stops after the first miss. Keep the
        # failure and check the remaining evidence on the same row.
        require(all(begin < sent < end for begin, sent, end in row["stamps"]), "invalid send")
        closed = row["closed"]
        require(closed == sorted(set(closed)) and waiting <= len(closed) <= slots
                and 0 <= closed[0] and closed[-1] < slots, "invalid closed clients")
        require(row["reused"] == slots - len(closed) + waiting, "missing survivor or newcomer")
        require(len(row["pss_kib"]) == 2 and min(row["pss_kib"]) > 0 and row["peak_kib"] > 0
                and row["server_ns"] > 0, "missing cost")
        issues.append(str(error))
        if str(error) == "admission deadline" and closed != list(range(len(closed))):
            issues.append("wrong set of closed clients")
    if len(row["closed"]) != waiting:
        issues.append("excess retirements")
    return issues


def review(directory):
    checks, builds, failures = [], {}, []
    for filename in ("first", "repeat"):
        path = directory/f"{filename}.jsonl"
        if filename == "repeat" and not path.exists():
            continue
        for row, point in zip(read(path), schedule(filename == "repeat"), strict=True):
            case, name = point
            require((row["case"], row["name"]) == point, "changed order")
            kind = "trace" if name in ARMS else name
            digest = row["sha256"]
            require(len(bytes.fromhex(digest)) == 32 and builds.setdefault(kind, digest) == digest,
                    "changed executable")
            if not row["passed"]:
                failures.append((filename, *point))
            if "error" in row:
                require(not row["passed"], "erased workload error")
                print("ERROR", point, row["error"])
                continue
            try:
                socket_checks(row)
            except ValueError as error:
                if (str(error) != "missing or unordered clock" or not row.get("delay_ms")
                        or row["sent_ns"] <= row["target_ns"]):
                    raise
                # A successful wire result cannot fix an invalid test
                # schedule. Keep the original failure, without changing
                # any times or claiming this case as a successful return.
                failures.append((filename, case, name, "late setup", str(error)))
                print("INVALID", filename, case, name, str(error))
                continue
            result, interval = watcher(row, checks)
            print(filename, case, name, "waiter ms", round((row["received_ns"]-row["start_ns"])/MS, 3),
                  "returned", "reuse_reply_ns" in row, result, interval)
    require(len(set(builds.values())) == 3, "need three distinct builds")
    for row, point in zip(read(directory/"controls.jsonl"), controls.schedule("plain"), strict=True):
        check_run(row, point, builds)
        if not passed(row["case"], row):
            failures.append(("control", *point))
        if row["case"] == "cost":
            print("cost", row["block"], row["lost"], row["noticed"], row["admission"])
        if row["case"] in ("shift", "return"):
            print(row["case"], row["block"], "waiters", [round(w["duration_ms"], 3) for w in row["waves"]])
        if row["case"] == "split":
            print(row["case"], row["block"], "waiter", row["waiter_ms"])
    for row, point in zip(read(directory/"bursts.jsonl"), bursts.schedule(), strict=True):
        issues = burst_result(row, point, builds)
        if issues:
            failures.append(("burst", *point, *issues))
        if "error" not in row:
            times = [end-begin for begin, _, end in row["stamps"]]
            print("burst", *point, "closed", len(row["closed"]), "reused", row["reused"],
                  "max ms", round(max(times)/MS, 3), "missed", sum(t >= bursts.WINDOW for t in times))
    require(lean([query for query, _ in checks]) == [verdict for _, verdict in checks], "Lean disagrees")
    print(len(checks), "timing checks matched Lean")
    for failure in failures:
        print("FAIL", *failure)
    return failures


if __name__ == "__main__":
    sys.exit(int(bool(review(Path(sys.argv[1]) if len(sys.argv)>1 else HERE))))
