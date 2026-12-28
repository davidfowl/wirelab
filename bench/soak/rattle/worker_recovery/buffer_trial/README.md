# Can two reservations reduce Rattle upload memory?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Candidate patch](fixed.patch) · [Measurements](samples.csv) · [Arithmetic](Stage.lean)

**The fixed-length candidate roughly halved final quiet RSS in both
orders. It still missed the 10% cold growth limit twice.** Keep the
ordinary implementation. This is a disposable build of the buffered
handler. No server setting or requirement changed.

![Four matched pairs of native Rattle processes. The staged fixed-length runs both finish below 39 MiB.](quiet.svg)

* With ordinary first, final fixed-load RSS fell from 81,868 to
  38,980 KiB (52.4%). With staged first it fell from 79,164 to
  38,392 KiB (51.5%). Both staged processes met the absolute peak
  and longer growth limits.
* Server CPU per checked operation fell by 28.8% and 17.5%. The
  latency comparison reversed. Scheduled GET p99 fell from 330 to
  121 ms in the first pair and rose from 98 to 107 ms in the second.
  The load driver itself used 1,674 and 1,292 ms of CPU in the first
  pair, versus 1,279 and 1,278 ms for ordinary and staged in the
  second pair. These are observations on one host.
* The first two quiet readings explain the rejection. Staged RSS
  rose by 4,564 and 4,560 KiB from period 1 to 2. By period 3 it had
  risen 14.84% and 14.86%. A six-period warmup would hide the miss.
  Next, compare the simultaneous body count and anonymous mappings
  in those first two periods. The size of the jump alone cannot
  identify what stayed resident.

All 10,368 checked operations succeeded. All 288 waves restored the
32 MiB credit. All eight cold checks missed. In the unchanged
chunked path, every start stayed within its peak allowance and
exceeded the longer growth limit. Live comparison and replay both
exited 1. This experiment measures the two framing workloads only.

| Start | Body | Collector | First quiet | Last quiet | Peak | Ceiling | Cold growth | Full growth |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | fixed | ordinary | 37,096 | 81,868 | 81,868 | 67,268 | +59.0% | +11.2% |
| 1 | fixed | staged | 32,376 | 38,980 | 38,980 | 67,276 | +14.8% | +3.3% |
| 2 | fixed | staged | 32,468 | 38,392 | 38,392 | 67,276 | +14.9% | +1.6% |
| 3 | fixed | ordinary | 35,904 | 79,164 | 79,164 | 67,268 | +85.2% | +7.3% |
| 4 | chunked | ordinary | 28,912 | 63,028 | 63,028 | 67,272 | +49.8% | +19.4% |
| 5 | chunked | staged | 32,960 | 62,916 | 62,916 | 67,276 | +33.0% | +14.5% |
| 6 | chunked | staged | 27,336 | 59,084 | 59,084 | 67,276 | +47.0% | +12.9% |
| 7 | chunked | ordinary | 31,984 | 61,120 | 61,120 | 67,272 | +38.4% | +25.6% |

Memory is in KiB. Each process completed 1,296 operations, including
720 independent GETs. CPU is in µs per checked operation. Server CPU
includes startup and shutdown. Client CPU includes the sampler and
excludes quiet intervals. Latency is in ms. Exchange starts at the GET
call. Scheduled time also includes waiting for the driver to make it.

| Start | Server CPU | Client CPU | Max exchange | Scheduled p99 | Max scheduled | Dispatch wait for that GET |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 3,093.1 | 1,789.4 | 17.32 | 330.074 | 345.150 | 327.829 |
| 1 | 2,201.9 | 1,220.5 | 14.90 | 121.081 | 126.006 | 120.337 |
| 2 | 2,092.5 | 1,195.9 | 27.82 | 107.155 | 107.208 | 103.006 |
| 3 | 2,536.8 | 1,283.0 | 14.92 | 98.499 | 107.227 | 97.289 |
| 4 | 2,176.6 | 1,147.0 | 19.27 | 95.749 | 103.805 | 84.540 |
| 5 | 2,197.6 | 1,226.8 | 10.30 | 123.253 | 126.169 | 122.968 |
| 6 | 2,010.7 | 1,129.2 | 34.87 | 83.930 | 87.712 | 82.502 |
| 7 | 2,136.4 | 1,136.5 | 16.14 | 91.622 | 95.511 | 90.938 |

## What happened just past the thresholds?

[The capacity probe](edges.csv) completed each of 46 cases on both
diagnostic builds. It varied sizes and withheld tails around 20, 256
and 320 KiB. During each pause a separate connection checked available
credit. The client then sent the tail and a pipelined `/free` request,
checked the length and checksum, and required a full credit reply on
the same socket (RFC 9112 §9.3). TCP determines the actual read splits.

The handler reported the following final vector capacities in bytes.
All 13 eligible fixed cases used exactly their declared length. That
was less than the ordinary capacity every time. All ten smaller fixed
controls and all 23 chunked controls had identical capacity on both
builds. Tiny uploads include zero and one byte.

| Fixed length | Ordinary | Staged |
| ---: | ---: | ---: |
| 20,481 | 20,481 | 20,481 |
| 262,145 | 491,520 | 491,520 |
| 300,000 | 393,216 | 393,216 |
| 327,679 | 491,520 | 491,520 |
| 327,680 | 491,520 | 327,680 |
| 327,681 | 491,520 | 327,681 |
| 4,194,304 | 6,291,456–7,864,320 | 4,194,304 |

One byte below the 327,680-byte cutoff, both
collectors still ended with 163,841 spare bytes. A vector's capacity
at completion cannot establish the peak during a pause.

## Which allocations change?

A fixed-length request declares its final size (RFC 9112 §6.3).
The [listener](../../../../../src/rattle/src/lib.rs) already reserves
that charge before sending `100 Continue` (RFC 9110 §10.1.1).
It passes an owning vector to the buffered handler. A small prefix
can still be all that arrives. Reserving everything on the first
byte [wasted space on incomplete requests](../allocation/).
[Waiting for the last growth](../last_growth/) left intermediate
allocations in place.

The [candidate](fixed.patch) keeps the ordinary worker scheduler,
ownership and direct reads. It changes the allocation request after
successful input only, for fixed bodies from 320 KiB through 4 MiB.
The two steps are as follows.

| Content accepted | Explicit minimum capacity | Why |
| --- | ---: | --- |
| Below 20 KiB | None | Keep the normal small vector. |
| 20 KiB to just below 256 KiB | 320 KiB | Skip several local size classes. |
| 256 KiB and up | Declared length | Avoid further doubling and spare space at completion. |

The [pinned allocator](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20)
uses its small classes through 258,048 bytes. The 320 KiB stage
holds the 256 KiB trigger plus one maximum 64 KiB direct read.
This skips the intermediate growth measured with the
[first fixed stage](../fixed_stage/).
A stalled 4 MiB upload with 256 KiB delivered can still own a
4 MiB vector. This is an explicit cost. The original budget applies
until the reply completes. Chunked bodies keep ordinary growth because
the receiver cannot know their final decoded length from the header.

[Stage.lean](Stage.lean) bounds each explicit target by the admitted
length and by 16 times the content received. It also checks the
one-read margin and rules out three increasing targets for one charge.
This is arithmetic over natural numbers, assuming the supplied length,
progress and window bounds. It does not verify
the source translation, allocator, physical pages or concurrent
server. Vector capacity differs from both the charge and RSS.

## What would qualify the change?

Run the [previous rotating sockets](../current_bursts/) in both orders
for each framing. Four cold starts per framing, 12 periods per start,
three waves per period. Use the original two-second GET limit, 10%
quiet growth on the first three periods and on the two halves, peak
at most startup plus 64 MiB, 64 workers, 32 MiB shared credit and
4 MiB bodies. No forced reclamation. Keep each process verdict and
each GET's release, dispatch and completion intervals. Require zero
errors and refusals, full credit, exact lengths and sums, a distinct
successful successor on every upload socket and clean shutdown.

Reject promotion on any missed memory or progress check. Use chunked
as the unchanged path to observe variation. Check small and medium
sizes separately before timing. Even clean results would require
additional mixed workloads and the full server gate before adoption.

## Reproduce on Linux x86-64

For the saved [timings](samples.csv), [waves](waves.csv),
[processes](attempts.csv) and [capacities](edges.csv), run these
commands in a checkout with Python 3.12 and Lean 4.19.

```bash
source env.sh
p=bench/soak/rattle/worker_recovery/buffer_trial
m=bench.soak.rattle.worker_recovery.buffer_trial
lean -DwarningAsError=true "$p/Stage.lean"
python -B -m "$m.edges"
python -B -m unittest "$m.test_trial"
python -B -m "$m.compare"
```

The [comparison](compare.py) exits 1 on a missed threshold, including
on replay. The tests check whether the misses were recorded.

For fresh trials build two isolated archives with Rattle 3237c149
and Bazel 9.3.1. The diagnostic builds add only a line to report
the vector's capacity on the existing checksum route. Use those
only for the [boundary checks](edges.py).

```bash
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in baseline stage; do
    tree="$out/$arm"
    mkdir "$tree"
    git archive 90329ad4 src/rattle | tar -xC "$tree"
    if [ "$arm" = stage ]; then
        patch -d "$tree" -p1 < "$p/fixed.patch"
    fi
    for kind in live sizes; do
        if [ "$kind" = sizes ]; then
            patch -d "$tree" -p1 < "$p/../last_growth/capacity.patch"
        fi
        (cd "$tree/src/rattle" && bazel build --lockfile_mode=error :soak)
        binary="$tree/src/rattle/bazel-bin/soak"
        cmp "$binary" "$binary.verdict"
        cp "$binary" "$out/${arm}_$kind"
        cp "$binary.verdict" "$out/${arm}_$kind.verdict"
    done
done
taskset -c 2-4 python tools/netns.py python -B -m "$m.edges" "$out/edges.csv" \
    --builds "$out/baseline_sizes" "$out/stage_sizes"
taskset -c 2-4 python tools/netns.py python -B -u -m "$m.compare" "$out/run" \
    --builds "$out/baseline_live" "$out/stage_live"
```

The recorded run used Python 3.12.14 on a shared host. It denied
network namespaces, so we used the host timing lock with ephemeral
loopback ports on CPUs 2–4. The baseline used the [previous native
build](../current_bursts/#reproduce). Between bd5a7246 and 90329ad4
the only Rattle changes were an unrelated reuse adapter, its build
target and notes.

We reused a Bazel graph with the lockfile enforced, checked it with
the [graph audit](../../../../../evidence/check-rattle-plan.py) and
ran fresh interface, bodies, contracts, theorem and typing actions
for the staged library. All three new executable publications ran
bodies, theorem, verdict and publish actions. Each executable matched
its verdict. The toolchain and unchanged component outputs came from
trusted caches.
