# Can a parked upload keep its own reader?

**Reject this change.** Reuse still missed quiet recovery on both
fixed-body starts. The excess shrank in one order and grew in the
other. Both times it cost more server CPU per fixed reply and
delivered fewer fixed replies per second. One mixed start also
recorded six traffic errors. The listener remains unchanged.

## Expected behavior before measurement

Start from the [staged request-body collector and guarded idle return](../fixed_stage/).
The current socket link drops an empty 8 KiB reader on every park and
allocates another when the next worker resumes it. Keep that reader only
when an admitted, partially collected body already owns at least twice
its capacity. No cross-socket transfer. An unread suffix must always
travel with the connection. Empty readers on incomplete heads, queued
replies and idle requests still drop immediately.

For RFC 9112 §§6.3, 7.1 and 9.3 preserve request framing, the complete
ordered suffix on reuse and all credit until the final reply. Keep the
same window, admission, deadlines and shutdown. Expect fewer repeated
allocations across mid-body parks at a cost of holding memory until the
next visit. The diagnostic changes only server code in a disposable
native tree. Use the original adapter, held controls and fixed, tiny,
partial and mixed checks. Preserve startup plus 64 MiB, 10% quiet growth,
all errors, progress and two-second GET limits. Reject on any miss.

## Which bytes can remain live?

[The candidate](reuse.patch) changes only the server's `Link::new`
and its caller in a temporary tree. It leaves the measured adapter
unchanged. At 3d50286b, `src/rattle/src/lib.rs` reserves the entire
fixed body or chunked limit before collecting a buffered body
(lines 1329–1386). At a mid-body park, `leave` passes the collected
vector with the incomplete cursor. The reservation stays charged.
On a park after a direct read, `step_direct` in
`src/rattle/src/request_body.rs` truncates any unfilled offer **before**
propagating the interruption. Spare capacity and zero-filled scratch
therefore cannot meet the reuse threshold on their own.
The parting worker owns the slot exclusively. On an empty reader it
takes and restores the upload cell before `Record::join` in
`src/rattle/src/room.rs` takes the upload for the departing guest.
This relies on no callback, failure or concurrent observer between
the take and restore. Nothing is pooled across owners.

Rattle 3237c149 `rattle/library/third_party/rust/std/src/io/buf_reader.rt`
lines 45–84 allocate a zeroed 8,192-byte vector on construction.
`Link::Buffered` can transfer that allocation to the next worker.
On an empty buffer, `read` dispatches to `read_more` and `fill_buf`
resets both indices before reading again (lines 216–222, 332–344).
No change to the socket, read width, parting decision, epoll interest
or remaining body deadline is intended.

[Reuse.lean](Reuse.lean) models the reader's unread suffix and
classifies each extra retained reader against the body already
collected. The total bound assumes one distinct live charge at least
as large as that content per retained empty reader. At 512 sockets,
8 KiB each, this allows up to **4 MiB** extra payload storage. With
the 32 MiB body budget the independent half-charge bound is 16 MiB.
These bounds cover requested reader storage only. Neither controls
the allocator's resident pages or time to release them. Nonempty
readers were already retained.

The existing TLC models still check the idle guard and listener
handover. Neither encodes the local slot cell or physical memory.
Native read traces, grants, successor replies and held-worker probes
test the consequences of a handoff. They cannot count reader reuse
or prove the branch was taken. In particular a no-op change can
preserve those responses and pass the same framing checks.

## Controls and failed attempts

The [first control](rejected/stage-waits.jsonl) recorded three
500 ms timeouts on the single worker. The existing check requires
exactly two. At f3a7eb49 the first command also rebound the old
manifest names during offline verification. Restricting the binding
to timed capture restored the §650 check. The same first control
still fails with `two quiet intervals`. The trace has no request
timestamps to identify the extra gap. For two workers, two timeouts
yielded exactly one 4.5 MiB unmap.

We left that failure in place and ran the [control set](controls/)
once more after both timed orders, under the same lock on a busy
host. It passed. The ten [traces](controls/stage-trace.jsonl) were
byte-identical across attempts. All 142 positive TCP reads and
19 fixed windows were checked, including 16,383 / 16,384 / 32,768
byte prefixes and the second pause. Grants, successor replies,
two-worker unmap, one-shot timer and clean stop passed. Both
held runs identified exactly one last arrival per wave, peer 0 of
one and peer 63 of 64, twice each. The preflights cannot prove
arbitrary workers will make progress.

No timed starts were retried. The forward mixed candidate's
[period 0](first/cold/inherit/work/samples.csv) had six errors.
The [driver](driver.txt) shows the first three reasons, all slow-head
deadlines. Its five misses count three displayed reasons plus
peak and growth. The high column below includes sampler peaks of
77,548 and 67,820 KiB on the two mixed peak misses, higher than
the driver's 77,308 and 67,696. Replaying both schedules strictly
stops at `progress or errors` on forward cold. The equal blocks and
reverse cold passed the existing block checks separately, including
recomputation of their memory failures. The table is arithmetic on
the original samples, including the rejected block. There is no
successful end-to-end proof replay for this pair.

## Reproduction

Use the [native setup](../fixed_stage/BUILD.md) and the same graph,
compiler and dependency pins. The current Git archive at 3d50286b
has the same Rattle tree as §657. During review, 050fed0e brought
new client exports and moved the trailer helper. The patch stack
still applied to its archive. No native result here transfers to
that changed source. Retain the measured §657 `stage` and
launcher. For the new pair, run the §657 build through `publish stage`
then apply `stage upload_reader/reuse`, `publish reuse`,
`stage activation/hold` and `publish hold`. Only `hold` changes
the adapter. The native actions here reused trusted unchanged
component artifacts and rebuilt the library and both adapters
from a clean Git archive. Compare each binary with its verdict.
Check the source tree before and after the held adapter with

```bash
python -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from bench.soak.rattle.worker_recovery.fixed_stage.source import BODY, HELD, PIN, apply, snapshot
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    rev = "3d50286b"
    subprocess.run(["git", "diff", "--exit-code", PIN, rev, "--", "src/rattle",
                    "evidence/check-rattle-plan.py"], check=True)
    data = subprocess.check_output(["git", "archive", rev, "src/rattle"])
    subprocess.run(["tar", "-xC", tmp], input=data, check=True)
    expected = snapshot(root)
    for name in ("idle_return/idle", "keep_one/guard", "fixed_stage/stage", "upload_reader/reuse"):
        apply(root, name)
    expected["src/request_body.rs"] = BODY
    expected["src/room.rs"] = "a622ecbbe592a3d6f9ab51258ae02d0623cb640b818df533ee5051598c6e3fa8"
    expected["src/lib.rs"] = "d2c783b90910465ea9171bac7f25d54b363ccd383f46c626f7f438c571927a6a"
    assert snapshot(root) == expected
    apply(root, "activation/hold")
    expected["checks/soak.rs"] = HELD
    assert snapshot(root) == expected
PY
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
d=$w/upload_reader
lean -DwarningAsError=true "$d/Reuse.lean"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m unittest "$m.fixed_stage.test_stage" "$m.guarded_residency.test_bands"
python -B -m "$m.idle_return.model.check"
python -B -m tests.server.shutdown.handover.rattle.model.check
```

Changing `width ≤ collected / 2` in a temporary copy to
`width ≤ collected` breaks the `extra` proof and admits 16,383
bytes. Removing the unconditional unread exception breaks `resume`
and drops the stored byte in the example. The original proof passes
at 16,384. Neither proof is a translation of native code.

For the original comparison use the §650 capture and replay directly,
binding only the two names, their digests and the §657 control check.
In the one-worker control files the existing `stage` **role** always
uses `reuse`'s binary digest and its held companion. The main timings
use the distinct names on the manifest. The old §657 pair and all
of its control records remain in [fixed_stage](../fixed_stage/).
From the repo root, with `$n` an absolute path to the measured pair,
held adapter and launcher, make a temporary command file:

```bash
pair=$(mktemp)
cat > "$pair" <<'PY'
from pathlib import Path
import sys
from types import SimpleNamespace
from bench.soak.rattle.worker_recovery.fixed_stage import controls
from bench.soak.rattle.worker_recovery.guarded_residency import capture, replay

here = Path("bench/soak/rattle/worker_recovery/upload_reader")
base = controls.pins()
lines = [s.split() for s in (here / "hashes").read_text().splitlines()]
pins = {k: v for v, k in lines}
assert set(pins) == {"stage", "reuse", "hold", "launch"}
assert len(set(pins.values())) == len(lines) == 4
assert all(len(v) == 64 and bytes.fromhex(v).hex() == v for v in pins.values())
assert all(pins[k] == base[k] for k in ("stage", "launch"))
assert all(pins[k] not in base.values() for k in ("reuse", "hold"))
replay.ARMS = ("stage", "reuse")
replay.pins = lambda: pins

def check(path, hashes):
    controls.ARMS = ("stage",)
    controls.check(path, {"stage": hashes["reuse"], "hold": hashes["hold"]})

mode, data, *args = sys.argv[1:]
data = Path(data)
if mode == "replay":
    replay.controls = SimpleNamespace(check=check)
    rows = replay.verify(data)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(replay.prior.failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
root = Path(args[0]).resolve()
capture.identify(root, pins)
if mode == "controls":
    controls.ARMS = ("stage",)
    controls.pins = lambda: {"stage": pins["reuse"], "hold": pins["hold"]}
    controls.capture(root / "roles", data / mode)
    check(data / mode, pins)
else:
    assert mode in ("first", "review")
    capture.ARMS, capture.pins = replay.ARMS, replay.pins
    raise SystemExit(capture.capture(root, data / mode, mode == "review"))
PY
# Expect progress or errors on forward cold.
python -B - replay "$d" < "$pair"
# Expect two quiet intervals on the original control.
{ sed '/^mode, data/,$d' "$pair"; echo 'check(here / "rejected", pins)'; } | python -B -
# Check the three other blocks separately with no changes to their data.
for block in first/equal review/equal review/cold; do
    { sed '/^mode, data/,$d' "$pair"; cat <<'PY'
driver = replay.previous
driver.ARMS = driver.COLD = replay.ARMS
folder, plan = sys.argv[1].split("/")
_, rows = driver.block(here / folder / plan, plan, folder == "review", pins)
for row in rows:
    print(row["work"], row["build"], row["misses"], row["over"])
PY
    } | python -B - "$block"
done
data=$(mktemp -d)
manifest=$PWD/$d/hashes
(cd "$n" && sha256sum -c "$manifest" && mkdir roles &&
    ln -s ../reuse roles/stage && ln -s ../reuse.verdict roles/stage.verdict &&
    ln -s ../hold roles/hold && ln -s ../hold.verdict roles/hold.verdict)
run_reader() {
    flock ../scratch/wire/timing.lock taskset -c 0,1,4 python tools/netns.py \
        python -B -u - "$1" "$data" "$n" < "$pair"
}
run_reader controls
run_reader first
run_reader review
python -B - replay "$data" < "$pair"
```

Run each command separately. Inspect failures before proceeding.
A threshold miss exits 1. Incomplete data must fail replay. This
host denied namespace creation with EPERM, so we used serialized
ephemeral loopback directly. The two orders used CPUs 0, 1 and 4
during unrelated native compilation on CPUs 2 and 3. The host and
its memory and scheduler were shared. Compare within each order
and avoid interpreting the absolute rates against earlier runs.

## Native observations

The one-worker control roles use `stage` for the candidate. Match
the recorded digest to [the manifest](hashes). The §657 comparison
still replays to 11 misses in 20 starts, with its misses and both
original mapping policies preserved.

The [forward](first/) and [reverse](review/) comparison uses fresh
starts with inherited page settings. Quiet growth excess is the
largest later quiet RSS above 110% of the first quiet reading,
in whole KiB. High is the larger driver or sampler peak, including
the retained kernel high-water reports. Short peaks can escape
sampling. These limits apply independently.

Throughput and server CPU use only active time and successful
replies. The driver values separate its CPU and runnable delay.
Observer CPU is separate in the raw samples. The worst period's
p99 and slowest GET distinguish a percentile from a deadline.

| Order | Work | Build | Quiet KiB | High / ceiling KiB | Replies | Replies/s | CPU µs/reply | p99 / max ms | Driver / queued ms | Excess KiB |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| first | equal | stage | 2916 / 3452 / 3500 | 38504 / 67212 | 6144 | 1262 | 683 | 67.6 / 251.97 | 2540 / 1817 | 293 |
| first | equal | reuse | 3164 / 3140 / 3140 | 41040 / 67236 | 6144 | 1560 | 498 | 85.75 / 160.69 | 1968 / 1540 | 0 |
| first | fixed | stage | 2556 / 2816 / 2884 | 33464 / 67224 | 144 | 255 | 5469 | 101.97 / 101.97 | 222 / 277 | 73 |
| first | fixed | reuse | 2580 / 2984 / 3236 | 37652 / 67236 | 144 | 125 | 6789 | 167.24 / 167.24 | 673 / 350 | 398 |
| first | tiny | stage | 2312 / 2284 / 2324 | 3812 / 67236 | 144 | 1150 | 287 | 18.03 / 18.03 | 56 / 25 | 0 |
| first | tiny | reuse | 2272 / 2292 / 4296 | 7760 / 67236 | 144 | 1933 | 279 | 14.66 / 14.66 | 37 / 6 | 1797 |
| first | partial | stage | 2464 / 2544 / 4308 | 37888 / 67188 | 144 | 310 | 3078 | 17.2 / 17.2 | 161 / 102 | 1598 |
| first | partial | reuse | 2608 / 2468 / 2504 | 31940 / 67236 | 144 | 311 | 3304 | 20.59 / 20.59 | 189 / 110 | 0 |
| first | mixed | stage | 4964 / 11268 | 57568 / 67236 | 11717 | 948 | 1070 | 197.89 / 266.01 | 5142 / 4713 | 5808 |
| first | mixed | reuse | 7120 / 18184 | 77548 / 67236 | 14716 | 1200 | 915 | 145.85 / 503.54 | 5069 / 4801 | 10352 |
| review | equal | reuse | 3080 / 3136 / 3372 | 38804 / 67148 | 6144 | 1409 | 419 | 84.5 / 121.12 | 1461 / 2599 | 0 |
| review | equal | stage | 3308 / 3356 / 3400 | 43300 / 67064 | 6144 | 825 | 553 | 107.17 / 636.04 | 2437 / 4524 | 0 |
| review | fixed | reuse | 2628 / 2660 / 2944 | 41144 / 67236 | 144 | 86 | 6958 | 201.27 / 201.27 | 493 / 1085 | 54 |
| review | fixed | stage | 2792 / 3024 / 3160 | 29472 / 67236 | 144 | 98 | 6718 | 292.66 / 292.66 | 277 / 1025 | 89 |
| review | tiny | reuse | 2264 / 2284 / 2300 | 7720 / 67240 | 144 | 294 | 359 | 88.85 / 88.85 | 105 / 205 | 0 |
| review | tiny | stage | 2264 / 2304 / 2404 | 7796 / 67236 | 144 | 393 | 712 | 98.96 / 98.96 | 71 / 117 | 0 |
| review | partial | reuse | 2560 / 2336 / 2272 | 36076 / 67240 | 144 | 220 | 3561 | 13.25 / 13.25 | 102 / 240 | 0 |
| review | partial | stage | 2548 / 2472 / 2772 | 35776 / 67184 | 144 | 200 | 4356 | 24.14 / 24.14 | 243 / 208 | 0 |
| review | mixed | reuse | 4568 / 9224 | 60268 / 67216 | 5061 | 412 | 2059 | 551.62 / 997.48 | 3806 / 6457 | 4200 |
| review | mixed | stage | 4084 / 14640 | 67820 / 67236 | 6119 | 486 | 1837 | 409.29 / 928.12 | 4127 / 5671 | 10148 |

Eleven of 20 starts exceeded quiet growth, six on stage and five
on reuse. Both mixed comparisons failed on both builds. Equal work
delivered the same 6,144 replies with less active server CPU on
reuse in both orders. Driver scheduling varied. In the reverse equal start, the stage
driver waited runnable for 4,524 ms versus 2,599 ms on reuse.

The fixed starts had no anonymous huge pages at quiet cuts. The
number of tasks with positive cumulative read bytes went from 37
to 38 on stage and 29 to 41 on reuse in the first order. In reverse
those counts went from 36 to 46 and 28 to 36. Matching request
counts did not match worker coverage.

In the forward tiny run, no one-byte upload could qualify for the
new branch. Reuse still grew from 2,272 to 4,296 KiB with a
2,048 KiB increase in anonymous huge pages. By contrast, forward
mixed reuse gained 12,288 KiB of anonymous huge pages with 64
positive readers at both quiet cuts. These observations cannot
identify live allocations or show that reader storage caused the
increase. Client scheduling and memory contention can also vary
between starts.

Keep #257, #4 and #9 open. A future change should first reduce
the fixed path's per-visit work without retaining more per-socket
storage. No sustained run, release verdict or new result for Blood
or C# follows from this Rattle-only policy.
