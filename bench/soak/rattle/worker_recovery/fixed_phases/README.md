# What stays resident after fixed uploads?

**Keep #257 open and the shipping listener unchanged.** Seven of
eight [concurrent](joint/) and four of eight [split](split/) starts
missed the quiet limit. Staging used less CPU for uploads under one
page policy, yet cost more for the concurrent work under the same
policy. Both orders completed every response. No peak exceeded
its limit and the slowest small GET took 262.24 ms.

## Expected behavior before measurement

Keep the [§659 concurrent fixed run](../stage_pages/) and all
of its limits. Also run the same three fixed periods per process
with the same 64 workers. Start the 20 pairs of GETs only after
all eight uploads finish. Check eight grants, the zero balance,
eight refusals followed by EOF, all eight body sums, both replies
per GET client, full credit at quiet, peak and 10% quiet growth.
Keep the original 15 s watchdog and all active clock costs. Do
this in both orders with both [§657](../fixed_stage/) executables,
under inherited and disabled listener huge page eligibility.

If reserving less memory cuts the cost of handling this upload
batch, the stage process should use less CPU from before the first
grant through the last upload reply. Check whether readers that
first become active after the uploads contribute any fresh pages
in the same [worker stack bands](../guarded_residency/). Keep
every measured verdict even if a sensitivity calculation could
remove a miss. See [the original plan at 9dd56934](https://github.com/davidfowl/wirelab/blob/9dd56934/bench/soak/rattle/worker_recovery/fixed_phases/README.md).

## CPU per upload

Each server cell is guarded / staged process CPU in ms divided by
24 uploads. Full columns include the 120 checked GET replies.
The split upload column includes grants, the zero balance probe,
eight refusals per period and the final body sums, before starting
any of the 20 GET clients. Driver columns sum CPU / runnable wait
in ms for those upload windows, separately for each listener.

| Order | Listener policy | Concurrent full | Split uploads | Split full | Guard driver | Stage driver |
|---|---|---:|---:|---:|---:|---:|
| First | Inherit | 43.567 / 75.904 | 26.179 / 55.046 | 40.802 / 68.626 | 241 / 68 | 614 / 181 |
| Review | Inherit | 75.419 / 48.275 | 31.118 / 36.765 | 58.095 / 50.485 | 283 / 119 | 286 / 139 |
| First | Disable | 44.848 / 59.502 | 27.822 / 22.307 | 44.803 / 37.754 | 270 / 34 | 291 / 76 |
| Review | Disable | 33.465 / 53.128 | 26.131 / 20.447 | 40.364 / 37.297 | 237 / 44 | 184 / 64 |

With huge pages disabled, the lower CPU for staged uploads and
higher CPU for concurrent work both survive removing any one
paired period in either order. With inherited settings the higher
CPU for staged uploads in review fails that check. The split
schedules recorded **zero anonymous huge pages at every quiet
sample** under both policies. Neither the policy nor the amount
of huge memory at quiet explains a CPU difference by itself.
Both executables include the guarded return and are diagnostic.
There was no shipping performance measurement here.

## Remaining resident memory

Each split row shows three ordinary quiet samples in KiB. The
two right columns count additional present pages in the last two
samples, relative to the first sample, only on tasks with zero
initial bytes read. Classify each such task by its **first**
positive read counter at either the upload cut or the following
GET cut. No task first observed reading at a later quiet probe
added any pages in these samples.

| Order | Policy | Listener | Quiet | Result | Upload cut | GET cut |
|---|---|---|---:|---|---:|---:|
| First | Inherit | Guard | 2580 → 2740 → 2984 | Miss | 0, 0 | 42, 84 |
| First | Inherit | Stage | 2592 → 2684 → 2896 | Miss | 0, 0 | 6, 24 |
| First | Disable | Guard | 2628 → 2780 → 2804 | Pass | 0, 4 | 0, 0 |
| First | Disable | Stage | 2620 → 2700 → 2820 | Pass | 0, 0 | 24, 42 |
| Review | Disable | Stage | 2556 → 2872 → 2892 | Miss | 0, 0 | 24, 24 |
| Review | Disable | Guard | 2532 → 2636 → 2692 | Pass | 0, 0 | 12, 12 |
| Review | Inherit | Stage | 2564 → 2680 → 2692 | Pass | 0, 0 | 12, 12 |
| Review | Inherit | Guard | 2584 → 3172 → 3068 | Miss | 0, 14 | 0, 0 |

In [reverse guard](split/review/inherit/quiet.jsonl) the middle
reading grew by 588 KiB, all in anonymous mappings marked
`nh` in smaps. No new reader contributed fresh band pages then.
Even giving all tasks credit for every fresh band page (21 pages,
84 KiB) leaves 3,088 KiB, 246 KiB above the largest whole KiB
allowed. At the last sample the same calculation leaves only
94 KiB over. Checking only the last sample hides the larger miss.
The next comparison should distinguish stack mappings beyond
the sampled bands from other `nh` mappings on returning workers
before choosing another allocator change. Mapping advice alone
does not identify the allocation or a missed idle cleanup.

## Evidence and limits

[Capture](capture.py) subclasses [Fixed](../../retention/fixed.py)
only for the split schedule. Clients await the same event. No
coroutine yields between checking the eighth successful upload,
recording the cut and releasing the clients. A second cut follows
completion and local close. The extra scans took 3.8–61.0 ms,
included in full active clocks and checked against the same RSS
ceiling. GET latency starts after release. Do not treat it as
end-to-end time for the waiting clients. A server CPU clock spans
all threads, including unrelated idle work in that process.

[Replay](replay.py) applies the original driver, scheduler, peak,
page policy, quiet, worker and stop checks. Capture checks live roster
order across cuts. Replay checks monotone counters. The first split upload cut includes the 50-byte readiness
probe, giving 33,555,713 bytes. Later periods add 33,555,663
before the GETs. GETs add 1,470 bytes each period, then quiet
probes and settlement follow. This assumes no unrelated reads
and each request consumed once. Moving one byte in each direction
between tasks at the boundary passes the aggregate check.
Pages are measured at quiet only. A first positive count cannot
date a page fault or identify which request or worker caused it.

[Cost.lean](../stage_pages/Cost.lean) checks all CPU triples
before rounding, including the isolated upload clocks. The
[band proof](../guarded_residency/Bands.lean) checks the remaining
gap separately at both later samples. These are arithmetic bounds.
[Phases.tla](Phases.tla) starts after the refusals and represents
successful finishes, clients reaching the event and clients
starting GETs. TLC explored 399 states at eight uploads and 20
clients. Under weak fairness of the next action, every client
starts and none starts early. Releasing after seven uploads
violates separation. Omitting the release violates progress.
The counts assume successful checksums and atomic event publication.
The model omits cancellation, time and network scheduling.
The prior return and handover model assumptions remain unchanged.

## Reproduce

Codex `root` independently ran review at 9dd56934 in a separate
archive on the same host and reproduced the 11 failures at
0484eee1. The same reviewer reproduced 11 phase tests and all
three TLC outcomes at 06dfa2ef. All 2,304 successes and 384 planned refusals remain in
the records. No resets, cuts or traffic errors occurred. Earlier
§657 and §659 replay still report 11/20 and 13/32 misses. Keep
#4 and #9 open. These bounded tests cannot establish sustained
load behavior or release readiness.

Use [the §657 build instructions](../fixed_stage/BUILD.md) and
set `n` to the directory containing the four publications and
matching verdicts. The shipping Rattle tree and diagnostic inputs
were unchanged at 61043212. The launcher rebuilt byte-identically.
The host denied network namespaces, so both agents ran without
the namespace launcher under the same exclusive lock. Run each
capture separately in order to retain the expected status 1.
Both replays also return 1 on the recorded misses.

```bash
source env.sh
w=$PWD/bench/soak/rattle/worker_recovery
p=bench.soak.rattle.worker_recovery.fixed_phases
out=$(mktemp -d)
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
cmp "$out/launch" "$n/launch"
(cd "$n" && sha256sum -c "$w/fixed_stage/hashes")
for app in guarded stage hold; do cmp "$n/$app" "$n/$app.verdict"; done
flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$p.capture" "$n" "$out"
flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$p.capture" "$n" "$out" --reverse
python -B -m "$p.replay" "$out"
python -B -m "$p.replay"
python -B -m unittest "$p.test_phases"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$p.model"
```
