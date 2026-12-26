"""Rejoin candidate histories with the original runqueue progress gate."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import tempfile

from tests.library import busy_progress as progress, busy_timeline as timeline, idle_slots
from ..busy_gap.validate import final_wait
from ..client_runqueue import summary
from ..driver_retirement import order
from ..resume_delay.report import LIMIT, classify
from .extract import MARKERS
from ..repeat_selection.pairs import pairs

ordered = timeline.ordered


def worker_path(own, client, lost):
    # Request numbers come from counting completed writes. Check the
    # entire sequential worker path, even far from a selected mark.
    # Watcher logs can interleave, including cancellation after release.
    worker = [e for e in own if e.name not in (*MARKERS, "cancelled", "readable")]
    exchange = ["idle", "read", "resume", "respond", "replied"]
    last = ["read_cancel", "shutdown"] if lost else ["read", "resume"]
    replies = client["replies"]
    expected = ["accept"] + exchange * len(replies) + ["idle", *last, "close", "release"]
    if [e.name for e in worker] != expected:
        raise ValueError("incomplete worker exchange sequence")
    for i, received in enumerate(replies):
        offset = 1 + len(exchange) * i
        _, read, _, respond, _ = worker[offset:offset + len(exchange)]
        if read.value != len(idle_slots.GET):
            raise ValueError("expected a whole GET in one idle read")
        ordered(client["sends"][i], read.ns, respond.ns, received)
    if not lost and worker[-4].value != 0:
        raise ValueError("missing final empty read")
    if any(e.value != e.ns // timeline.MS for e in worker if e.name == "idle"):
        raise ValueError("wrong idle stamp")


def short_pauses(row, history, retained):
    extra = {}
    queue = row["name"].endswith("-queue")
    for i, n, verified, attempt, sleep, markers in history.get("short", []):
        if (any(type(t) is not int for t in (i, n, verified, attempt)) or n < 2
                or (i, n) in retained or (i, n) in extra or attempt - verified >= LIMIT
                or len(markers) != (8 if queue else 6)):
            raise ValueError("invalid supplemental interval")
        start, finish = sleep
        ordered(verified, start, finish, attempt)
        classify([start, *markers[:6], finish], "restore")
        if queue:
            before, after = markers[6:]
            if (type(before) is not int or type(after) is not int or
                    not 0 <= before <= after < 2**63):
                raise ValueError("invalid supplemental queue counters")
        extra[i, n] = verified, attempt
    return extra


def observe(peer, miss, polls, start, end):
    index, client = peer["index"], peer["client"]
    sends, sent, replies = (client[k] for k in ("sends", "sent", "replies"))
    if ("prefix" in client or not 1 <= len(replies) <= progress.ROUNDS + 1
            or len(sends) != len(replies) + int(miss is not None)
            or not len(replies) - 1 <= len(sent) <= len(sends) - 1):
        raise ValueError("expected sequential whole GETs")
    if miss is None:
        if len(replies) != progress.ROUNDS + 1 or "failure" in client:
            raise ValueError("incomplete client")
    else:
        if (client["failure"] != {k: miss[k] for k in ("index", "number", "failed", "error")}
                or len(replies) != miss["number"] or "worker" not in miss):
            raise ValueError("missing or ambiguous loss")
    ordered(start, sends[0], replies[0])
    for n in range(1, len(sends)):
        stop = replies[n] if n < len(replies) else miss["failed"]
        ordered(replies[n-1], sends[n], stop, end)
        if n <= len(sent):
            ordered(sends[n], sent[n-1], stop)

    own = [timeline.Event(*event) for event in peer["events"]]
    if any(type(n) is not int for e in own for n in (e.ns, e.slot, e.port, e.value, e.extra)):
        raise ValueError("invalid worker event")
    accepted = timeline.connection(own, progress.SLOTS)
    if accepted.port != client["port"] or not 0 < accepted.port <= 65535:
        raise ValueError("wrong connection")
    worker_path(own, client, miss is not None)
    counts = Counter(e.name for e in own)
    if (counts["respond"] != len(replies) or counts["replied"] != len(replies)
            or counts["cancelled"] != counts["retire"]
            or counts["read_cancel"] != int(miss is not None)
            or counts["shutdown"] != int(miss is not None)):
        raise ValueError("inconsistent worker outcomes")
    close, release = (timeline.one(own, k).ns for k in ("close", "release"))
    ordered(accepted.ns, close, release)
    decisions = pairs(own, polls)
    if not decisions:
        raise ValueError("no attributable selection")
    cancellations = [e.ns for e in own if e.name == "cancelled"]
    claims = [e.ns for e in own if e.name == "retire"]
    for claim, cancelled in zip(claims, cancellations, strict=True):
        ordered(claim, cancelled)
    matched = False
    joined_rechecks = 0
    for mark, poll, candidate, cas in decisions:
        n = sum(e.name == "replied" and e.ns <= mark.ns for e in own)
        if not 1 <= n < len(sends):
            raise ValueError("no follow-up after selected idle mark")
        previous = timeline.exchange(own, client, n-1)
        ordered(previous["replied"], mark.ns, poll, candidate.ns, cas.ns)
        result = dict(index=index, number=n, port=accepted.port, slot=accepted.slot,
                      mark=mark.ns, stamp=mark.value, poll=poll, scan=candidate.extra,
                      candidate=candidate.ns, decision=cas.name, observed=cas.extra, decision_ns=cas.ns,
                      **previous, follow=sends[n], close=close, release=release)
        if n > len(sent):
            raise ValueError("missing send completion marker")
        if n == len(replies):
            if matched or cas.name != "retire":
                raise ValueError("ambiguous final selection")
            final_wait(own, mark.ns, n)
            result.update(read_cancel=timeline.one(own, "read_cancel").ns,
                          shutdown=timeline.one(own, "shutdown").ns, eof=miss["failed"])
            ordered(cas.ns, result["read_cancel"], result["shutdown"], close)
            if any(e.name == "read" and e.value > 0 and e.ns > previous["read"] for e in own):
                raise ValueError("unexpected later read on failed client")
            result["sent"] = sent[n-1]
            if any(miss["worker"].get(k) != v for k, v in result.items()):
                raise ValueError("different original worker")
            matched = True
            outcome = "lost"
        else:
            current = timeline.exchange(own, client, n)
            ordered(mark.ns, current["read"], current["resume"], current["replied"], close)
            result.update(next_read=current["read"], sent=sent[n-1])
            rechecks = [e for e in own if e.name == "recheck_read" and mark.ns < e.ns <= current["read"]]
            if rechecks:
                joined_rechecks += 1
                extra, = rechecks
                read, = [e for e in own if e.name == "read" and e.ns == current["read"]]
                if extra.value != read.value or cas.name != "retire":
                    raise ValueError("inconsistent recheck")
                ordered(cas.ns, extra.ns, read.ns)
                ordered(sends[n], extra.ns)
                outcome = "verified after recheck"
            elif cas.name == "retire":
                ordered(candidate.ns, current["resume"])
                outcome = "verified on original read"
            else:
                # The worker must have read the next request to clear the
                # old stamp. The resume log itself can lag the atomic swap.
                ordered(current["read"], cas.ns)
                if cas.extra != -1 and not any(
                        e.name == "idle" and e.value == cas.extra == e.ns // timeline.MS
                        and mark.ns < e.ns <= cas.ns for e in own):
                    raise ValueError("rejection without newer stamp or busy worker")
                outcome = "verified after rejection"
        yield result, outcome
    if joined_rechecks != counts["recheck_read"]:
        raise ValueError("unmatched recheck")
    if matched != (miss is not None):
        raise ValueError("missing final decision")


def check(row, history):
    if row["name"] != history["name"]:
        raise ValueError("different launch")
    waiter, pressure = history["waiter"], row["pressure"]
    polls = history["polls"]
    start, end = row["before"][2], row["after"][0]
    ordered(start, waiter["start"], waiter["connected"], waiter["sent"], waiter["received"], end)
    accept = pressure["accept_ns"]
    if (not polls or polls[0] != pressure["poll_ns"]
            or any(type(t) is not int or not waiter["start"] <= t < accept for t in polls)
            or any(a >= b for a, b in zip(polls, polls[1:]))
            or type(waiter["port"]) is not int or not 0 < waiter["port"] <= 65535
            or (accept - waiter["start"]) / timeline.MS != row["start_to_accept_ms"]
            or (waiter["received"] - accept) / timeline.MS != row["accept_to_reply_ms"]):
        raise ValueError("wrong waiter or poll")
    misses = {m["index"]: m for m in row["misses"]}
    attempts = {(i, n): (verified, attempt) for i, n, _, verified, attempt in row["retained"]}
    extra = short_pauses(row, history, attempts)
    indices, ports, slots = set(), {waiter["port"]}, set()
    counters = Counter()
    records = []
    for peer in history["peers"]:
        i, port = peer["index"], peer["client"]["port"]
        if (type(i) is not int or not 0 <= i < progress.SLOTS or i in indices or port in ports
                or "failure" in peer["client"] and i not in misses):
            raise ValueError("duplicate or invalid incumbent")
        indices.add(i)
        ports.add(port)
        observed = list(observe(peer, misses.get(i), polls, start, end))
        first = observed[0][0]
        slot = first["slot"]
        if slot in slots:
            raise ValueError("duplicate slot")
        accepted = peer["events"][0][0]
        if not accepted < polls[0] < first["close"] <= first["release"]:
            raise ValueError("incumbent did not own its slot at the first poll")
        if slot == pressure["slot"]:
            ordered(first["release"], accept)
        slots.add(slot)
        for worker, outcome in observed:
            key = (i, worker["number"])
            pause = attempts.get(key)
            if pause is None and outcome != "lost":
                pause = extra.pop(key, None)
            if pause != (worker["received"], worker["follow"]):
                raise ValueError("selection does not match a retained client interval")
            ordered(pressure["poll_ns"], worker["poll"], accept)
            if outcome == "verified after recheck":
                counters.update(["recheck_read"])
            counters.update(["candidate", worker["decision"]])
            records.append((worker, outcome))
    if (extra or not misses.keys() <= indices or len(misses) != row["failed"]
            or history["counts"] != {k: counters[k] for k in MARKERS}):
        raise ValueError("missing selection or lost client")
    return records


def contrasts(launch):
    """Match opposite outcomes within one launch, after successful swaps."""
    # Preserve the original report's EOF order when several triples fit.
    lost = sorted((t for t, outcome in launch if outcome == "lost"), key=lambda t: t["eof"])
    verified = [t for t, outcome in launch if t["decision"] == "retire" and outcome != "lost"]

    def key(t):
        return t["poll"], t["scan"], t["number"], order.classify(t)

    # NoCut uses true for the two endpoints. Check both ways to label
    # them and take at most one witness per direction in this launch.
    triples = []
    for label, outer, middle in (("reply", verified, lost), ("EOF", lost, verified)):
        for t in middle:
            matches = [u for u in outer if key(u) == key(t)]
            if len(matches) < 2:
                continue
            short, *_, long = sorted(matches, key=pause)
            if pause(short) < pause(t) < pause(long):
                triples.append((label, (short, t, long)))
                break
    equal = [(a, b) for a in lost for b in verified if key(a) == key(b) and a["stamp"] == b["stamp"]]
    return triples, equal


def pause(worker):
    return worker["follow"] - worker["received"]


def prove_ages(examples):
    if not examples:
        return
    lines = [Path(__file__).with_name("Age.lean").read_text(), "open SelectionHistory"]
    for lost, verified in examples:
        samples = ["⟨" + ", ".join(str(t[k]) for k in ("poll", "scan", "stamp", "number")) + "⟩"
                   for t in (lost, verified)]
        lines.append(f"example : Conflict {samples[0]} {samples[1]} := "
                     "opposite _ _ (by decide) (by decide)")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Ages.lean"
        path.write_text("\n".join(lines) + "\n")
        subprocess.run(["lean", "-DwarningAsError=true", path], check=True, timeout=90)


def replay(saved, histories):
    records = list(map(json.loads, saved.read_text().splitlines()))
    rows = records[1:]
    observed, triples, equal = [], [], []
    for row, history in zip(rows, map(json.loads, histories.read_text().splitlines()), strict=True):
        launch = check(row, history)
        observed.extend(launch)
        examples, same_age = contrasts(launch)
        equal.extend(same_age)
        if same_age:
            a, b = same_age[0]
            print(row["name"], len(same_age), "equal-age pairs, first EOF / reply indices and age",
                  a["index"], b["index"], a["scan"] - a["stamp"])
        for label, example in examples:
            triples.append(example)
            print(row["name"], label, "at both ends (index, follow-up, pause ms)",
                  [(t["index"], t["number"], round((t["follow"]-t["received"])/timeline.MS, 3))
                   for t in example])
        for t, outcome in launch:
            if t["decision"] == "retire" and order.classify(t) == "after_attempt":
                print(row["name"], t["index"], t["number"], outcome,
                      "ms from candidate to attempt, send return and worker read or cancellation",
                      [round((t[k] - t["candidate"]) / timeline.MS, 3)
                       for k in ("follow", "sent", "next_read" if outcome != "lost" else "read_cancel")])
    counts = Counter()
    for t, outcome in observed:
        label = order.classify(t)
        counts[outcome, label] += 1
    for key, count in sorted(counts.items()):
        print(*key, count)
    prove_ages(equal)
    print("Lean checked", order.prove([t for t, _ in observed], triples), "selection intervals,",
          len(triples), "pause counterexamples and", len(equal), "equal-age pairs", flush=True)
    summary.replay(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("histories", type=Path)
    if not __debug__:
        parser.error("enable assertions")
    args = parser.parse_args()
    replay(args.summary, args.histories)
