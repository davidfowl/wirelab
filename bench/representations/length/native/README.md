# Does parsing the length once help native Rattle?

[Issue #281](https://github.com/davidfowl/wirelab/issues/281) · [Trial](trial.patch) · [Regression cases](checks.patch)

**Keep the current Rattle reader.** The trial removes an 8-byte temporary
digit vector in the measured fixed-body cases. None of the three listener
comparisons shows a repeatable ordinary-case advantage. All three show
higher median paired CPU on the padded input. The later shared-core
control also shows enough noise to rule out a precise speed estimate.
The [trial](trial.patch) stays in this directory. No API change is needed.

A POST carries three body bytes and two X-Trace fields. The application uses
both X-Trace values and never asks for the spelling of Content-Length.
The original reader normalizes the digits, checks the limit, copies the
normalized spelling into a vector and converts it again after reading the
fields. Even a thousand leading zeros leave only one digit to copy.

The trial uses a bounded count. It stops arithmetic above the body limit,
continues checking syntax, and represents oversized response metadata by one
value above the limit. Selection still captures the original spelling. The
endpoint API, body admission, section limits and response framing stay the same.

## Original listener

The [original](original/) executable pair used the Rattle source at
`cdbdca5e` with and without the trial. `d89f8edc` has the same Rattle tree
and the timing driver's generalized fixed-path support. Six alternating
pairs ran 4,096 then 16,384 requests per process on a shared Linux x86-64
machine. The short pass and the padded run shared CPU 4. The longer run
allowed CPUs 3 and 4. Numbers in the CPU, RSS and p99 columns are medians
per build. Percentage changes use the median of the six paired changes.

| Fixed body | CPU µs per exchange | Paired CPU | CPU wins | Final RSS KiB | p99 µs |
|---|---:|---:|---:|---:|---:|
| Short | 8.43 → 8.85 | −0.3% | 3/6 | 1,282 → 1,280 | 188 → 185 |
| Longer | 32.27 → 45.48 | +32.0% | 2/6 | 1,284 → 1,282 | 1,815 → 1,663 |
| 1,024 digits | 13.63 → 15.91 | +16.7% | 1/6 | 1,314 → 1,316 | 287 → 398 |

The small GET control moved +14.5% and then −13.0%. The chunked echo
moved +4.5% and then −5.9%. Private dirty pages on the padded run doubled
from 656 to 1,312 KiB with only a 2 KiB difference in RSS. Page accounting
cannot establish allocation costs. The original measurements give no
repeatable speed improvement.

## After the listener change

On [5d1969a](5d1969a/) both sides include the quiet-connection change.
The seven ordinary executables matched their verdicts. The native build
passed the same public cases plus client framing and idle connection
checks, including 320 connections on eight workers. The timing consumers
again passed the endpoint checks and five pipelined requests.

| Fixed body | CPU µs per exchange | Paired CPU | CPU wins | Final RSS KiB | p99 µs |
|---|---:|---:|---:|---:|---:|
| Short | 8.25 → 8.31 | +0.4% | 3/6 | 980 → 1,026 | 150 → 158 |
| Longer | 57.31 → 54.60 | +0.1% | 3/6 | 1,016 → 1,006 | 2,001 → 2,115 |
| 1,024 digits | 16.81 → 17.70 | +7.1% | 1/6 | 1,014 → 1,036 | 471 → 487 |

The small GET moved +14.4% then −16.9%. The chunked echo moved −5.3%
then +32.1%. The short and longer fixed-body changes are small relative
to those controls. The padded input again used more CPU in five pairs.
Both versions check every digit. The trial also updates the bounded
count for each leading zero. The original strips those zeros before
converting the remaining digit twice. The measurements cover the entire
exchange and cannot isolate the cost of either loop.

## After the contiguous reader

[6d0ee54b](6d0ee54b/) includes the field reader from #315. The ordinary
candidate passed seven verdict comparisons. The public server checks
included 130 split heads, 268 split bodies and three rounds of eight
budgeted uploads. Both timing builds passed the endpoint and pipeline checks.

| Fixed body | CPU µs per exchange | Paired CPU | CPU wins | Final RSS KiB | p99 µs |
|---|---:|---:|---:|---:|---:|
| Short | 9.89 → 11.22 | +13.4% | 1/6 | 1,112 → 1,100 | 197 → 382 |
| Longer | 71.01 → 71.52 | +2.3% | 3/6 | 1,062 → 1,098 | 2,560 → 2,208 |
| 1,024 digits | 14.66 → 16.20 | +17.8% | 2/6 | 1,128 → 1,128 | 293 → 319 |

The longer chunked control used 46.3% less CPU even though its request
has no length. Avoid comparing absolute CPU between passes or attributing
the large swings to arithmetic. A separate slow-reply crowd check on
optimized rustc builds of `2391602a` and the trial timed out on both,
including a repeat without compiler load. That check remains inconclusive.

## Reproduce the historical pairs

Use the pinned compiler from [setup-rattle.sh](../../../../scripts/setup-rattle.sh).
Stage 4, stage 5 and the installed compiler matched the recorded SHA-256.
The ordinary build compares seven executables against their own verdicts.
The disposable timing binaries have **no proof verdict**. The two additional
Rust test files run under the rustc compatibility toolchain.

Use two fresh sibling paths per pair. The first comparison used `cdbdca5e`
for the baseline and `d89f8edc` plus the patches for the trial. For a later
pair, set both revisions to the same public commit. At `5d1969a`, append
`client_framing quiet_connections` to the suite list. At `6d0ee54b` add
those two plus `slow_heads slow_bodies`. Run with exclusive
loopback ports and choose available CPUs.

```sh
set -eu
source env.sh
study=$PWD/bench/representations/length
base=$PWD/../rattle-before
trial=$PWD/../rattle-after
out=$PWD/../scratch/length-native
git worktree add --detach "$base" cdbdca5e
git worktree add --detach "$trial" d89f8edc
git -C "$trial" apply "$study/native/trial.patch" "$study/native/checks.patch"
mkdir -p "$out"/{repeat,padded}
(
  cd "$trial"
  python -B evidence/check-rattle-plan.py
  targets=(wire hello store handler_checks client_example activation duplex_progress)
  (cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build --jobs=3 "${targets[@]/#/:}")
  for name in "${targets[@]}"; do
    cmp "src/rattle/bazel-bin/$name" "src/rattle/bazel-bin/$name.verdict"
  done
  export RATTLE_EXAMPLE=src/rattle/bazel-bin/hello RATTLE_EXE=src/rattle/bazel-bin/wire
  for suite in consumers framing_edges early_refusal cve_public; do
    python -B -m "tests.library.$suite" rattle
  done
  rustc --edition=2024 -A dead_code --test src/rattle/compat_tests.rs -o "$out/checks"
  "$out/checks"
  bash src/rattle/checks/representations.sh
)
m=bench.representations
python -B -m "$m.length.build" "$base" "$out" --candidate "$trial" --native
for side in before after; do python -B -m "$m.specialize.check" "$out/$side" native; done
python -B -m "$m.paths.check" "$out" native
pair=("$out/before" "$out/after" --engines native --cases fixed)
taskset -c 4 python -B -m "$m.specialize.run" "${pair[@]}" small echo --rounds 64 > "$out/native.csv"
taskset -c 3,4 python -B -m "$m.specialize.run" "${pair[@]}" small echo --rounds 256 > "$out/repeat/native.csv"
taskset -c 4 python -B -m "$m.length.padded" "${pair[@]}" --rounds 64 > "$out/padded/native.csv"
python -B -m "$m.length.report" --native-only "$out"
```

For replay alone, substitute the saved directory for the output path.
The replay checks the exchange counts, rotating case order, alternating
process order, finite costs and reply signatures across all three passes.

## Memory on the newer listener

The [finite probe](capacity.py) uses two copies of
[8cca392c](https://github.com/davidfowl/wirelab/tree/8cca392c). Each runs
the endpoint protocol over the same in-memory transport. The selected route
returns the exact length spelling. The other POST route returns its body.
A GET and a chunked POST exercise the path without Content-Length.
Two independent runs produced identical [48 observations](8cca392c/capacity.csv)
at read widths of 8,192, 64 and 1 byte.

| Request | Temporary digit capacity B | Selected length capacity B |
|---|---:|---:|
| GET or chunked | 0 → 0 | 0 → 0 |
| Three or 4,096 body bytes, spelling ignored | 8 → 0 | 0 → 0 |
| Same bodies, spelling selected | 8 → 0 | 8 → 8 |
| 1,024 digits, spelling ignored | 8 → 0 | 0 → 0 |
| 1,024 digits, spelling selected | 8 → 0 | 1,024 → 1,024 |

The native compiler reports 24 bytes for the original optional vector and
16 for the trial's optional count. That is a type size. The compiler can
keep part of the value in registers. Capacity is sampled just after the
head, before the original consumes the temporary digits. It excludes
allocation metadata, input assembly, response storage and all other
fields. These measurements establish a specific storage saving without
assuming an equivalent change in resident memory or total allocation.
The [rustc observation](../) of one byte saved on an ordinary length uses
a different compiler and allocator.

## Alternating short bursts on 8cca392c

The [identical](8cca392c/identical.csv) and [changed](8cca392c/interleaved.csv)
runs used one shared CPU. Each row below compares six pairs. The first
percentage compares two copies of the original executable, using exactly
the same order as the trial. A negative change favors the second process.

| Workload | Identical CPU | Trial CPU | Trial wins | Trial RSS | Trial p99 |
|---|---:|---:|---:|---:|---:|
| Fixed | +6.3% | −2.8% | 3/6 | +0.7% | −5.3% |
| Padded | +17.3% | +8.5% | 0/6 | +2.0% | +17.2% |
| Chunked | +1.2% | −11.6% | 4/6 | +2.0% | +5.9% |
| Two clients | −13.8% | +17.4% | 0/6 | +0.7% | +24.5% |

The two-client control favored the second copy in **all six pairs**.
The trial lost all six. This is why a win count alone is insufficient.
If a profile later shows digit normalization dominating, compare an
implementation that skips leading zeros before the bounded conversion
and still validates the complete spelling. Start with buffered inputs,
then require a repeat under mixed traffic before changing the server.

## Reproduce the newer comparison

Use the same tools as above. With two new siblings at `8cca392c`, add
the same tests on each side and apply the parser change only to the trial.
This comparison uses the optimized timing and instrumented builds. Neither
has a verifier verdict. The compatibility checks exercise the response
metadata, refusal precedence and selected spelling on both versions.

```sh
set -eu
source env.sh
study=$PWD/bench/representations/length
base=$PWD/../length-control
trial=$PWD/../length-count
out=$PWD/../scratch/length-current
mkdir "$out"
git worktree add --detach "$base" 8cca392c
git worktree add --detach "$trial" 8cca392c
git -C "$base" apply "$study/native/checks.patch"
git -C "$trial" apply "$study/native/checks.patch" "$study/native/trial.patch"
for tree in "$base" "$trial"; do
  (cd "$tree" && rustc --edition=2024 -A dead_code --test src/rattle/compat_tests.rs -o "$out/tests" &&
    "$out/tests" --test-threads 1 && bash src/rattle/checks/representations.sh)
done
m=bench.representations
python -B -m "$m.length.build" "$base" "$out" --candidate "$trial" --native
for side in before after; do python -B -m "$m.specialize.check" "$out/$side" native; done
python -B -m "$m.paths.check" "$out" native
git show dc6f22f:bench/representations/native/Peer.rs.inc > "$out/Peer.rs.inc"
python -B -m "$m.length.native.capacity" "$out/probe" --build "$base" "$trial" --peer "$out/Peer.rs.inc" > "$out/capacity.csv"
python -B -m "$m.length.native.capacity" "$out/probe" > "$out/repeat.csv"
cmp "$out/capacity.csv" "$out/repeat.csv"
for mode in identical interleaved; do
  taskset -c 4 python -B -m "$m.length.native.control" "$out" "$mode" > "$out/$mode.csv"
done
python -B -m "$m.length.native.control" "$out" replay
```

The control uses the [same two-listener driver](../../gains/control.py)
as the field-reader experiment. Each pair warms two processes. Six
pairs alternate their ports and rotate the four workloads. Bursts switch
between the listeners in ABBA order on one CPU. The first capture runs
the original executable twice. The second changes one executable.
The mixed workload has two clients and eight request shapes. The ordinary
and padded replies must match. The workload unit test checks the two
request spellings independently.
