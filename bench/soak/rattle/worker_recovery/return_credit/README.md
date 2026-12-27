# Does a second idle pass recover late frees?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Guarded staging](../shared_idle/) · [Earlier cold misses](../process_pages/)

## Expected behavior before measurement

A worker's first cleanup can run while another worker still owns a
buffer. The owner can drop that buffer later without waking its
allocating thread. Try one follow-up after another 500 ms idle, only
after a successful first return. For both passes, leave at least one
other waiter counted when claiming cleanup. A real guest cancels any
follow-up and starts a new cycle. A skip disarms the timer. No loop
of cleanup passes, barrier, forced settlement or worker retirement.

Keep the existing single-pass policy as a distinct control. Preserve
its stronger one-release-per-guest check and show where the new
experiment fails it. Count guest visits, guard claims, completed
returns and denied attempts by worker. A return alone cannot tell us
whether any page was unmapped.

Use the same 64 workers, full credit checks, 10% cold growth and
startup plus 64 MiB peak. Require the original fixed, tiny, partial
and mixed work, deadlines, responses, per-client progress and clean
stop. Preserve all earlier failures. No change to system settings,
production code or release gates.

## Decision

**Reject the retry.** On both orders mixed quiet RSS exceeded the
10% limit even with the second pass. On the reverse run the candidate
also exceeded startup plus 64 MiB. The worker counters showed no
denials in any of the 20 diagnostic starts. No observed guard decision
prevented a cleanup before the final snapshots.

The [first](first/) and [reverse](review/) series used the same two
native executables. Codex `root` ran the reverse from another archive
at [53d29a28](https://github.com/davidfowl/wirelab/commit/53d29a28a38959c47f42d595c541998310b0a46c)
on this host. Each block paired a fresh ordinary listener with the
indicated diagnostic for every workload. First ran one pass before
two, ordinary first within each pair. Review reversed both choices.
Every block returned 1. Keep the original [driver and sampled
peak decisions](../shared_idle/#what-the-checks-cover).

The paired tables cover the 24 starts in three blocks with no
response errors. They give every quiet reading, the gap at the worst later
reading against the first and the remaining gap if we could subtract
only the incremental anonymous huge pages from each later reading.
The last calculation is hypothetical. Nothing is subtracted from
the verdicts. Memory is in KiB, CPU in process µs per checked reply
including shutdown. GET p99 is the largest small-GET period p99.
Client CPU and runnable time off CPU cover the driving thread during
active traffic.

### Two rejected reverse blocks

The ordinary listener failed twice during [reverse mixed
traffic](review/failed.txt). A steady client received an incomplete
read and a slow request exceeded its deadline. The driving thread
waited 2.978 and 3.726 seconds runnable. The maximum sampling gap
reached 1.368 seconds. These shared-host data cannot attribute the
failures to the server, the client or either policy. Keep the observed
quiet increase from 32,160 to 58,752 KiB. In the same block the
single-pass listener missed quiet growth for partial uploads
(2,544 to 4,832 KiB) and mixed traffic (4,188 to 8,368 KiB).

[Replay](replay.py) pins that whole [block](review/one/) and its
[worker snapshots](review/one.jsonl) and requires the original
response check to reject it. Codex `root` repeated the [eight
starts](repeat/one/) with the same binaries and command order. The
[repeat](repeat/failed.txt) again missed the slow request deadline.
Its ordinary mixed RSS grew from 66,492 to 94,932 KiB against a
67,220 KiB peak limit. Its driving thread waited 3.918 and 3.525
seconds runnable. The single-pass listener missed cold growth for
fixed uploads (2,660 to 3,000 KiB) and mixed traffic (4,380 to
8,940 KiB).

Both blocks remain rejected. No comparison of single-pass against
ordinary in reverse order qualified. Keep the failures separate
from numerical checks of the worker counters. The latter include
both blocks. The repeat was serialized under the timing lock but
other builds continued on this host. Recheck the deadlines on an
isolated machine before attributing either miss.

### Diagnostic listener

| Series and mode | Work | Quiet | Gap | Remaining | Peak / limit | Replies | Server CPU | GET p99 ms | Driver CPU / wait ms |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| first one | fixed | 2636 → 4960 → 4864 | 2061 | 13 | 37184 / 67236 | 144 | 10490.3 | 122.41 | 960 / 240 |
| first one | tiny | 2352 → 2320 → 2428 | 0 | 0 | 5816 / 67256 | 144 | 1420.4 | 18.32 | 88 / 26 |
| first one | partial | 2344 → 2488 → 2492 | 0 | 0 | 37296 / 67252 | 144 | 9591.0 | 25.08 | 311 / 151 |
| first one | mixed | 4180 → 16792 | 12194 | 0 | 79084 / 67252 | 17325 | 979.7 | 86.59 | 6367 / 3418 |
| first two | fixed | 2660 → 2804 → 2876 | 0 | 0 | 37136 / 67252 | 144 | 10638.0 | 158.47 | 553 / 337 |
| first two | tiny | 2292 → 2324 → 2292 | 0 | 0 | 5756 / 67252 | 144 | 413.8 | 19.94 | 42 / 21 |
| first two | partial | 2368 → 2400 → 2468 | 0 | 0 | 37216 / 67248 | 144 | 9581.1 | 46.89 | 362 / 96 |
| first two | mixed | 8136 → 14216 | 5267 | 0 | 62116 / 67252 | 8741 | 1654.2 | 147.19 | 5575 / 4161 |
| review two | fixed | 2536 → 2872 → 5204 | 2415 | 367 | 39940 / 67156 | 144 | 7166.3 | 85.32 | 428 / 125 |
| review two | tiny | 2292 → 2292 → 2304 | 0 | 0 | 9752 / 67252 | 144 | 1848.4 | 30.68 | 106 / 34 |
| review two | partial | 2348 → 2276 → 2372 | 0 | 0 | 41032 / 67252 | 144 | 5171.3 | 12.21 | 153 / 226 |
| review two | mixed | 4088 → 10272 | 5776 | 0 | 76344 / 67252 | 7800 | 1636.2 | 177.86 | 4395 / 5424 |

### Ordinary listener paired with each mode

| Series and mode | Work | Quiet | Gap | Remaining | Peak / limit | Replies | Server CPU | GET p99 ms | Driver CPU / wait ms |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| first one | fixed | 29160 → 45476 → 55388 | 23312 | 23312 | 55388 / 67212 | 144 | 9972.1 | 102.29 | 777 / 234 |
| first one | tiny | 3700 → 3960 → 4184 | 114 | 114 | 4184 / 67216 | 144 | 1669.6 | 21.07 | 90 / 51 |
| first one | partial | 29308 → 36920 → 45708 | 13470 | 13470 | 45708 / 67216 | 144 | 9424.8 | 35.25 | 584 / 53 |
| first one | mixed | 69344 → 96764 | 20486 | 20486 | 96764 / 67216 | 20114 | 760.7 | 99.78 | 6916 / 3026 |
| first two | fixed | 30276 → 41072 → 58588 | 25285 | 25285 | 58588 / 67220 | 144 | 13559.8 | 254.05 | 746 / 301 |
| first two | tiny | 3700 → 4172 → 4408 | 338 | 338 | 4408 / 67216 | 144 | 952.5 | 15.71 | 42 / 4 |
| first two | partial | 31024 → 36448 → 47560 | 13434 | 13434 | 47560 / 67220 | 144 | 6708.2 | 19.19 | 268 / 104 |
| first two | mixed | 64832 → 86316 | 15001 | 15001 | 86316 / 67204 | 9078 | 1616.7 | 198.26 | 5767 / 3978 |
| review two | fixed | 39572 → 54260 → 61212 | 17683 | 17683 | 61212 / 67216 | 144 | 7322.9 | 100.26 | 457 / 230 |
| review two | tiny | 3644 → 3708 → 4300 | 292 | 292 | 4300 / 67156 | 144 | 942.4 | 24.05 | 57 / 2 |
| review two | partial | 36176 → 44196 → 48356 | 8563 | 8563 | 48356 / 67216 | 144 | 5355.5 | 46.41 | 289 / 249 |
| review two | mixed | 76732 → 91928 | 7523 | 7523 | 91928 / 67136 | 7368 | 1271.5 | 268.45 | 4032 / 5885 |

These 24 starts had 73,018 checked replies, 921 refusals, 354 cuts
and 6,424 resets. All 66 periods recovered 32 MiB of credit. The
minimum steady progress was 147 per mixed period and the longest
small GET took 1,085.05 ms. A sampling gap reached 587 ms. Brief
peaks could escape. Seventeen starts missed at least one memory gate.
Ordinary missed growth in all twelve starts. One pass missed two
of four and two passes missed three of eight.

The retry had lower mixed GET p99 than ordinary twice but took more
CPU per reply both times. Its mixed peak fell below the budget only
in the first order. Different reply counts, 3–6 seconds of runnable
client delay in mixed traffic and shared-host variability rule out
a reliable speedup claim.

The forward single-pass fixed test illustrates why all later readings
matter. With the first sample fixed at 2,636 KiB, the middle value
needed to fall by 2,061 KiB. Both later readings reported 2,048 KiB
more anonymous huge pages. Removing those would still leave 13 KiB
at the middle reading. It would cover the final reading. The single-pass
mixed peak was 78,988 KiB by the driver, 79,084 KiB including the
sampler. Both exceeded 67,252 KiB. [Tests](test_pass.py) retain these
failures alongside the [previous](../process_pages/) examples.

## What did the workers do?

Each settlement records all 64 worker rows. For each position count
an active interval if guest visits increased since the previous
settlement, starting at zero on a new listener. Compare increases in
the two completed-call counts on that same position. A call can relate
to earlier work and a late guest can still be waiting for its timer.

| Policy | Guest visits | Completed first | Completed retry | Active intervals | With first | With retry |
|---|---:|---:|---:|---:|---:|---:|
| One | 7,404 | 2,126 | 0 | 1,300 | 1,300 | 0 |
| Two | 4,940 | 1,585 | 967 | 881 | 881 | 854 |

Every claim had a matching return by the last snapshot. In 583
cumulative rows the retry exceeded one return per guest. No row
exceeded two. The totals include three single-pass blocks and two
retry blocks. They are not matched rates.

In the reverse fixed test with two passes, the final 5,204 KiB
reading needed to drop 2,415 KiB. Only 2,048 KiB of new anonymous
huge pages appeared. The unnamed mappings with no-huge-page advice
grew 620 KiB. Even a full hypothetical huge-page saving leaves
367 KiB. Both mixed retry misses fit within the incremental huge
pages. Neither measurement identifies an allocation. Next separate
resident pages that survive a completed cleanup from pages touched
after it. Record the relevant map sizes and returned spans on a
disposable listener before considering another timer change.

[Direct controls](guard.jsonl) made a GET, waited 1.25 seconds and
asked for a snapshot on the same connection. Both one-worker
processes showed one denial and no call. Both two-worker processes
showed a completed first call. Only the retry showed a second.

The original prediction of two guest visits failed. An [initial
one-worker observation](extra_visit.jsonl) saw three and exited 1.
We retained that record, then collected all four controls. Three
had three visits, so the original prediction still exits 1. For
example, the [worker](../../../../../src/rattle/src/shutdown.rs#L222-L249)
can return a connection to the pool before its first head is ready.
These counters cannot distinguish that case from other extra visits.

The [tests](test_pass.py) reject a one-worker cleanup that numeric
budgets alone allow. Moving a retry to a worker with no completed
first return also fails. Consistently permuting all worker positions
still passes. The [single](one-credit.jsonl) and [retry](two-credit.jsonl)
modes restored credit in both fixed and chunked completion orders at
one and four workers. Lean checked all eight grant sequences.

## What was checked?

[The patch](returns.patch) adds one optional follow-up to the [guarded
shared stage](../shared_idle/). A buffer freed on another worker can
be processed late. The pinned [local heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L740-L757)
processes delayed frees during trimming. A call to
[release_kept](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/alloc.rt#L10-L19)
also affects shared kept blocks. Neither call guarantees the kernel
reclaims a single page. Two calls can give up reuse twice.

The disposable adapter accepts `one` or `two` after the port, workers
and budget. It keeps the original routes, including empty `/settle`.
[Capture](capture.py) replaces only the diagnostic's settlement URI
with `/settle?returns`. No extra request or deliberate wait. Both modes count
the same actions. Each has the cost of a 64-row counter array, atomic
updates, response formatting and extra bytes. This can change RSS and
worker scheduling compared with the uninstrumented build.

Each worker records guest visits (including closing work), first
claims, returns and skips, then second claims, returns and skips.
A guest can serve several requests and a single exchange can involve
many guest visits. A claim reserves cleanup while leaving another
worker counted available. A return increments after the call finishes.
Neither records bytes. The settlement handler reads each worker's
sequentially consistent counters in reverse order, after its own
guest visit. These individual reads can race ongoing work. Positions
are worker indices and cannot be joined to OS task IDs.

[Lean](Pass.lean) bounds calls over arbitrary finite sequences of
visits, successful cleanup, denials and stale events. It also checks
each cumulative row. Given one writer, no wrap, monotone counters
and valid writer states when reading first claims, first returns and
second claims, reverse reads preserve the inequalities. Reading the
guest count before first claims could show zero visits and one
claim. A return can lag its claim. A difference of cumulative counts
does not give a linearizable event log.

[TLC](Retry.tla) extends [IdlePool](../idle_return/model/IdlePool.tla)
with the number of successful cleanups since a worker's last guest.
It checks the guarded model with skips, two workers, one new arrival,
a racing stop and weak fairness for arrival, stop, returns, service
and exit. Accounting, single ownership, service, shutdown and a
counted waiter at arrival held over 116 states for one pass and 328
for two. The stronger single-pass invariant fails on claim, finish,
claim. This model has no clock or allocator and does not require
timeouts to occur. A counted waiter may already have another event.
It cannot prove availability for arbitrary arrival patterns.

[Replay](replay.py) uses the original [burst](../burst/replay.py),
[quiet](../shared_idle/replay.py) and [poll](../process_pages/quiet.py)
checks, including all later RSS samples against the first and eight
extra expected request bytes on the diagnostic. The byte count assumes
every planned request is consumed once, stable tasks and no additional
worker reads, including a matching number of bytes. It excludes mixed
work. Across 90 fixed-count periods Lean inferred five to seven
polls per period. It cannot time a particular worker. Full credit and exact checked
responses still apply to all workloads. Earlier counterexamples remain
in force.

## Reproduce

Linux x86-64, native Rattle 3237c149 and the identical server tree
`da4732ba31fa066cde30adc8c03626357a8a0e5d` at 9957beed. Reuse the
[ordinary binary](../shared_idle/#reproduction). For the diagnostic
we audited the same Bazel action graph, checked both library sources
and the adapter were inputs, then ran fresh library Interface through
Typing and adapter Bodies through Publish with cached component
dependencies. This trusts the dependency cache and recorded graph.
Normalizing empty context lines in the patch left byte-identical
applied sources. Compare each executable with its compiler verdict.
The archive replay pins both digests. A fresh capture needs matching
builds in both orders and controls.

Build from the repository root with tools beside the checkout.
Keep outputs on failure. Each finite series uses an exclusive timing
lock. Network namespace creation was denied here, so we coordinated
exclusive ephemeral loopback on CPUs 2–4, omitting `python tools/netns.py`.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery.return_credit
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir -p "$out/run" ../scratch/wire
for arm in ordinary diagnostic; do
    mkdir "$out/$arm"
    git archive 9957beed src/rattle | tar -xC "$out/$arm"
    if [ "$arm" = diagnostic ]; then
        for p in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard return_credit/returns; do
            git -C "$out/$arm" apply "$PWD/$w/$p.patch"
        done
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
ordinary="$out/ordinary/src/rattle/bazel-bin/soak"
diagnostic="$out/diagnostic/src/rattle/bazel-bin/soak"
run_trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
run_trial "$m.guard" "$diagnostic" >"$out/run/guard.jsonl"
for mode in one two; do
    run_trial "$m.credit" "$diagnostic" "$mode" >"$out/run/$mode-credit.jsonl"
done
run_trial "$m.capture" "$ordinary" "$diagnostic" "$out/run/first"
run_trial "$m.capture" "$ordinary" "$diagnostic" "$out/run/review" --reverse
python -B -m "$m.replay" "$out/run"
```

The separate repeat called
`capture.compare(ordinary, diagnostic, "one", repeat, True)`
with a fresh directory and the same exclusive lock. Archive replay
requires both rejected blocks. Fresh runs receive no exemptions.

Offline archive checks require Lean 4.19.0 and the pinned TLC jar.
Expect a final “Replay complete” line and exit 1 with the failed gates.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery.return_credit
python -B -m "$m.replay"
python -B -m unittest "$m.test_pass"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.model"
```
