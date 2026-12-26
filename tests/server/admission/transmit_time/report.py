"""Associate one Linux byte ID with each completed write, preserving losses."""
import json
from pathlib import Path
import subprocess
import tempfile

from tests.library import busy_progress as progress, idle_slots
from tests.server.admission.busy_gap.report import trial
from tests.server.admission.receive_stamps.stamps import offsets
from .run import schedule

HERE = Path(__file__).resolve().parent
LIMIT = 100_000_000


def unsigned(*values):
    if any(type(v) is not int or v < 0 for v in values):
        raise ValueError("expected unsigned integers")


def interval(record, offset, split, number, start, end):
    ident, wall = record
    unsigned(ident, wall, number, start, end)
    if type(split) is not bool or number > 40:
        raise ValueError("expected whole or split writes 0 through 40")
    # A nonfinal split write sends the G of the successor as its last byte.
    if ident != 37 * (number + 1) - 1 + int(split and number < 40):
        raise ValueError("unexpected TCP byte ID")
    lo = max(start, wall - offset[1])
    hi = min(end, wall - offset[0])
    if hi < lo:
        raise ValueError("TX outside its possible interval")
    return lo, hi


def followups(trace):
    if len(idle_slots.GET) != 37 or progress.ROUNDS != 40:
        raise ValueError("unexpected request schedule")
    before, after = trace["before"], trace["after"]
    offset = offsets(before, after)
    progress.timeline.ordered(trace["start_ns"], before[0], before[2], after[0], after[2], trace["end_ns"])
    peers, waiter, packets = trace["clients"], trace["waiter"], trace["tx"]
    ports = [str(p["port"]) for p in [*peers, waiter]]
    if len(set(ports)) != len(ports) or set(packets) != set(ports):
        raise ValueError("unexpected TX connection set")
    stamp, = packets[ports[-1]]
    interval(stamp, offset, False, 0, waiter["connected"], waiter["received"])
    for index, peer in enumerate(peers):
        port = peer["port"]
        records = packets[str(port)]
        starts = peer["sends"]
        if len(records) != len(starts) or len(peer["sent"]) != len(starts) - 1:
            raise ValueError(f"missing send or TX sample for client {index}")
        for number, (start, record) in enumerate(zip(starts, records, strict=True)):
            # No assumption that the last byte was transmitted by sendall's
            # return. A split write can end with a byte of the next request.
            end = after[0]
            required = number + int(trace["split"] and number < 40)
            if required < len(peer["replies"]):
                end = min(end, peer["replies"][required])
            lo, hi = interval(record, offset, trace["split"], number, start, end)
            if number:
                verified = peer["replies"][number - 1]
                post = peer["sent"][number - 1]
                unsigned(verified, post)
                progress.timeline.ordered(verified, start, post, end)
                yield dict(index=index, port=port, number=number, record=record, verified=verified,
                           attempt=start, lo=lo, hi=hi, post=post, end=end)


def stats(rows):
    before = [r["lo"] - r["attempt"] for r in rows]
    after = [r["post"] - r["hi"] for r in rows]
    elapsed = [r["post"] - r["attempt"] for r in rows]
    return dict(count=len(rows),
                crossings=[r for r in rows if r["post"] - r["attempt"] >= LIMIT], attempt_to_post_ms=progress.distribution(elapsed),
                attempt_to_tx_lower_ms=progress.distribution(before),
                tx_to_post_lower_ms=progress.distribution(after),
                long_send=sum(t >= LIMIT for t in elapsed),
                long_before=sum(t >= LIMIT and gap >= LIMIT for t, gap in zip(before, elapsed, strict=True)),
                long_after=sum(t >= LIMIT for t in after),
                tx_later_than_post=sum(r["post"] < r["lo"] for r in rows),
                widest_ns=max(r["hi"] - r["lo"] for r in rows),
                before=rows[before.index(max(before))], after=rows[after.index(max(after))])


def joined(miss):
    w, r = miss["worker"], miss["tx"]
    if (miss["index"], miss["number"], w["port"], w["received"], w["follow"], w["sent"]) != (
            r["index"], r["number"], r["port"], r["verified"], r["attempt"], r["post"]):
        raise ValueError("mismatched client, worker or attempt")
    progress.timeline.ordered(w["mark"], w["candidate"], w["decision_ns"])
    if w["close"] < r["lo"]:
        if r["attempt"] < w["candidate"] and w["decision_ns"] <= w["close"]:
            return "crossed"
        return "after send shutdown"
    if r["hi"] < w["candidate"]:
        return "before retirement"
    return "unresolved"


def prove(samples, crossed):
    text = (HERE / "Order.lean").read_text()
    for i, (split, r) in enumerate(samples):
        values = [r[k] for k in ("verified", "attempt", "lo", "hi", "post")]
        unsigned(*values, r["number"], r["record"][0])
        text += f'\ndef sample{i} := Transmit.checked ' + " ".join(map(str, values)) + " (by decide)" * 4
        text += (f'\nexample : Transmit.lastId {str(split).lower()} {r["number"]} = '
                 f'{r["record"][0]} := by decide\n')
    for i, (r, w) in enumerate(crossed):
        values = [r["attempt"], w["candidate"], w["decision_ns"], w["close"], r["lo"]]
        unsigned(*values)
        text += f'def crossing{i} := Transmit.crossed ' + " ".join(map(str, values)) + " (by decide)" * 4 + "\n"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Observed.lean"
        path.write_text(text)
        result = subprocess.run(["lean", path], capture_output=True, text=True, timeout=90)
        if result.returncode or "sorry" in result.stdout:
            raise ValueError(result.stdout + result.stderr)


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("expected separate CPUs")
    missed, samples, crossed = [], [], []
    for name, case, mode in schedule():
        folder = root / name
        trace = json.loads((folder / "clients.json").read_text())
        result = trial(folder, settings, "apart", case)
        progress.check_window(trace)
        if trace["client_mode"] != mode or result["client_cpu_ns"] != trace["client_cpu_ns"]:
            raise ValueError("client mode or CPU mismatch")
        spans = [post - start for p in trace["clients"]
                 for post, start in zip(p["sent"], p["sends"][1:])]
        result.update(send_samples=len(spans), send_ms=progress.distribution(spans),
                      long_samples=sum(t >= LIMIT for t in spans))
        if mode == "tx":
            result.update(before=trace["before"], after=trace["after"])
            try:
                rows = list(followups(trace))
                tx = result["tx"] = stats(rows)
                samples.extend((trace["split"], r) for r in [tx["before"], tx["after"], *tx["crossings"]])
                keyed = {(r["index"], r["number"]): r for r in rows}
                for miss in result["misses"]:
                    r = miss["tx"] = keyed[miss["index"], miss["number"]]
                    samples.append((trace["split"], r))
                    if "worker" in miss:
                        miss["order"] = joined(miss)
                        if miss["order"] == "crossed":
                            crossed.append((r, miss["worker"]))
            except (KeyError, ValueError) as exc:
                result["tx_error"] = str(exc)
        elif any(k in trace for k in ("tx", "before", "after")):
            raise ValueError("unexpected TX data on plain connection")
        print(json.dumps(dict(name=name, throttles=trace["throttles"], metrics=trace["metrics"], **result)))
        if (result["failed"] or result["waiter_error"] is not None or
                any(k in result for k in ("exception", "tx_error", "inconclusive"))):
            missed.append(name)
    prove(samples, crossed)
    if missed:
        raise SystemExit("Lost replies or incomplete runs in " + ", ".join(missed))
