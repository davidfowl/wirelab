# Can a parked upload keep its own reader?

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

## Reproduction

Use the [native setup](../fixed_stage/BUILD.md) and the same graph,
compiler and dependency pins. The current Git archive at 3d50286b
has the same Rattle tree as §657. Retain that measured `stage` and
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
capture.ARMS = replay.ARMS = ("stage", "reuse")
capture.pins = replay.pins = lambda: pins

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
    raise SystemExit(capture.capture(root, data / mode, mode == "review"))
PY
python -B - replay "$d" < "$pair"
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
