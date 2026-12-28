"""Grade reuse and admission independently, retaining losses in the old directory."""
from argparse import ArgumentParser
import json
import subprocess
from pathlib import Path

from . import move_capture as capture
from ..gates import require

HERE = Path(__file__).resolve().parent
MODEL = HERE.parents[3] / "spec/vigil/refill_edge.vigil"
MS = 1_000_000
LIMIT = 1000 * MS


def ordered(seq):
    return all(type(t) is int and t > 0 for t in seq) and seq == sorted(seq)


def assess(r, case, pins=capture.PINS):
    n, delay, arm = case
    require((r["n"], r["delay"], r["arm"], r["sha256"]) ==
            (n, delay, arm, pins[arm]) and "failure" not in r, "case or failure")
    require(len(r["ports"]) == len(set(r["ports"])) == 10 and
            all(0 < port <= 65535 for port in r["ports"]), "ten connections")
    require(min(r[k] for k in ("server_ns", "client_ns", "peak_kib")) > 0, "costs")
    require(len(r["checks"]) == 7 and ordered([r[k] for k in (
        "filled", "arrival", "offer", "ending", "idle", "closing", "ninth", "start",
        "connected", "sent", "received")] + r["checks"]), "wave order")
    require(r["arrival"] - r["filled"] >= 120 * MS and
            35 * MS <= r["closing"] - r["idle"] and
            r["closing"] - r["offer"] < 100 * MS, "handover gap")

    lost = "reuse_error" in r
    if delay:
        require(r["target_ns"] == r["idle"] + delay and
                ordered([r["sent"], r["target_ns"], r["reuse_send_ns"], r["reuse_sent_ns"]]),
                "scheduled return")
        if lost:
            require("announced" not in r and "reuse_reply_ns" not in r and
                    ordered([r["reuse_sent_ns"], r["reuse_failed_ns"], r["end"], r["checks"][0]]),
                    "lost return")
        else:
            require("end" not in r and r["announced"] is True and
                    ordered([r["reuse_sent_ns"], r["reuse_reply_ns"], r["checks"][0]]),
                    "announced return")
    else:
        require(not any(k.startswith("reuse_") for k in r) and "announced" not in r and
                ordered([r["received"], r["end"], r["checks"][0]]), "quiet retirement")

    if arm.endswith("_marked") and (not delay or lost):
        notice, confirm = (list(map(int, mark.split())) for mark in r["marks"])
        event, now, done, stamp, key, epoch, moved, freed = notice
        require((event, freed, confirm[0], confirm[-1]) == (1, 0, 2, 1) and
                confirm[3:7] == [stamp, key, epoch, moved] and 0 <= key < 8 and epoch > 0,
                "changed election")
        require(ordered([r["ending"], stamp, r["closing"]]) and
                ordered([r["start"], now, done, r["received"]]) and
                ordered([now + 50 * MS, confirm[1], confirm[2], r["received"]]), "confirmation")
        if arm == "new_marked":
            require(r["closing"] <= moved <= r["ninth"] and stamp + 925 * MS <= now, "release")
        else:
            require(r["offer"] <= moved <= r["ending"] and moved < stamp and
                    stamp + 100 * MS <= now, "offer")
    else:
        require(r["marks"] == [], "unexpected retirement marks")

    waits = (r["ninth"] - r["arrival"], r["received"] - r["start"])
    return lost, waits


def projection(r, lost, wait):
    events = [(r["start"], "next_wait"), (r["received"], "next_reply")]
    if r["delay"]:
        events.append((r["reuse_send_ns"], "comes_back"))
        if not lost:
            events.append((r["reuse_reply_ns"], "reused_reply"))
    errors = [name for name, bad in (("keep_return", lost), ("next_admission", wait >= LIMIT)) if bad]
    expected = "violates " + ", ".join(errors) if errors else "holds"
    title = f'{r["arm"]} watches {r["n"]} return {r["delay"] // MS}'
    return f'trace "{title}"\n  expect {expected}\n' + "".join(
        f'  {event}(1) {(stamp-r["start"]) // MS}\n' for stamp, event in sorted(events, key=lambda item: item[0]))


def check_elections(rows):
    vectors, expected = [], []
    for r in rows:
        if not r["marks"]:
            continue
        notice, confirm = [list(map(int, line.split())) for line in r["marks"]]
        vector = (notice[3], notice[6], r["closing"], notice[1], confirm[1])
        vectors.append(",".join(map(str, vector)))
        expected.append("protected" if max(notice[6], r["closing"]) >= notice[3] and
                        notice[1] - notice[3] < 925 * MS else "eligible")
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "ReleaseMove.lean", *vectors], text=True, timeout=60)
    require(result.splitlines() == expected, "Lean decisions")
    return expected


def replay(path, reverse, trace=None, pins=capture.PINS, pause=False):
    require(capture.LIMIT == 1 and capture.RETURN == 350 * MS, "timing policy")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    failed = False
    marks = []
    for r, case in zip(rows, capture.order(reverse, pins, pause), strict=True):
        lost, (first, second) = assess(r, case, pins)
        require(("begin_ns" in r) == pause, "wrong pause mode")
        if pause:
            require(r["quiet"] == 8 and ordered([r["sent"] + 50 * MS, r["begin_ns"],
                    r["begin_ns"] + 200 * MS, r["finish_ns"], r["received"]]), "quiet interval")
            require(0 <= r["pause_server_ns"] <= r["server_ns"] and
                    0 < r["pause_client_ns"] <= r["client_ns"], "pause costs")
        failed |= lost or max(first, second) >= LIMIT
        marks.append(projection(r, lost, second))
        print(*case, "lost" if lost else "ok", first/MS, second/MS, r["server_ns"]/MS)
    if any(arm.endswith("_marked") for arm in pins):
        print('at the original notice with release protection', check_elections(rows))
    if trace:
        with trace.open("x") as out:
            out.writelines(marks)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    raise SystemExit(replay(**vars(parser.parse_args())))
