"""Compare verified GETs with the six client upload-to-checksum intervals."""
from statistics import median

from ..report import require


def verify(joined, windows, bodies):
    require((len(joined), len(windows), len(bodies)) == (180, 9, 54), "split workload")
    counts = dict(before=0, overlap=0, gap=0, after=0, trigger_overlap=0)
    timed, triggered = [], []
    previous = 0
    for turn, window in enumerate(windows):
        trigger, received, done = (window[k] for k in ("trigger", "received", "done"))
        require(window["turn"] == turn and previous <= trigger <= received <= done, "wave order")
        require(min(window["helper_cpu_ns"], window["helper_queued_ns"]) >= 0, "helper counters")
        previous = done

        batch = bodies[6 * turn:6 * (turn + 1)]
        require({b["lane"] for b in batch} == set(range(1, 7)), "upload lanes")
        last = trigger
        for b in batch:
            require(b["turn"] == turn and last <= b["start"] <= b["finish"] <= done, "upload order")
            last = b["start"]
        first_start, last_finish = batch[0]["start"], max(b["finish"] for b in batch)

        def overlaps(start, finish):
            # A gap between two uploads or a shared endpoint earns no overlap.
            return any(max(start, b["start"]) < min(finish, b["finish"]) for b in batch)

        for lane, row in enumerate(joined[20 * turn:20 * (turn + 1)]):
            require((row["period"], row["wave"], row["lane"]) == (*divmod(turn, 3), lane), "GET lane")
            entered, complete = row["entered"], row["complete"]
            require(received <= row["scheduled"] <= entered <= complete <= done, "GET window")
            if complete <= first_start:
                counts["before"] += 1
            elif entered >= last_finish:
                counts["after"] += 1
            elif overlaps(entered, complete):
                counts["overlap"] += 1
            else:
                counts["gap"] += 1
            counts["trigger_overlap"] += overlaps(trigger, complete)
            timed.append(complete - entered)
            triggered.append(complete - trigger)

    return dict(**counts, median_timed_ns=median(timed), median_trigger_ns=median(triggered),
                helper_cpu_ns=sum(w["helper_cpu_ns"] for w in windows),
                helper_queued_ns=sum(w["helper_queued_ns"] for w in windows))


def correlate(joined, windows, bodies, servers, waves, attempt, *, mode="separate"):
    """Cross-check the independent process against the original wave and successor clocks."""
    counts = verify(joined, windows, bodies)
    require(attempt["begin_ns"] <= windows[0]["trigger"] and windows[-1]["done"] <= attempt["end_ns"],
            "windows outside attempt")
    dispatch = {s["marker"]: s["dispatch"] for s in servers}
    for turn, (window, wave) in enumerate(zip(windows, waves, strict=True)):
        trigger = window["trigger"]
        limit = trigger + wave["batch_ns"] - wave["initial_ns"]
        batch = bodies[turn * 6:(turn + 1) * 6]
        late = mode in ("late", "held")
        require(("released" in window) == late, "wrong trigger mode")
        release = window.get("released", trigger)
        if late:
            require(batch[-1]["start"] <= release <= window["received"], "early or stale release")
        gets = joined[turn * 20:(turn + 1) * 20]
        complete = max(r["complete"] for r in gets)
        for b in batch:
            held = mode == "held"
            require(("paused" in b) == ("resumed" in b) == held, "wrong upload mode")
            if held:
                require(b["start"] <= b["paused"] <= release and
                        complete <= b["resumed"] <= b["finish"], "last byte outside hold")
            successor = dispatch[f"/echo?{turn}-{20 + b['lane']}"]
            require(b["finish"] <= successor <= limit, "checksum successor")
        for row in gets:
            require(row["complete"] <= limit, "GET outside credit probes")
            row["from_trigger"] = row["complete"] - trigger
            row["before_last"] = row["complete"] < batch[-1]["start"]
            row["to_release"] = release - trigger
            row["to_receive"] = window["received"] - release
            row["active"] = sum(b["start"] <= row["entered"] < b["finish"] for b in batch)
    return counts
