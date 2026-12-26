# Can incremental growth keep the benefits of both strategies?

[Worker memory #257](https://github.com/davidfowl/wirelab/issues/257) · [Native experiment](growth.patch) · [Lean](Growth.lean) · [Raw capacities](capacity.csv) · [Timed replay](replay.py)

**Keep the candidate experimental.** The new collector solved the
two capacity examples that motivated this change. In this run an
ordinary full-size chunked upload held almost 8 MiB of vector capacity.
An earlier attempt to prevent that asked for 4 MiB even for one byte.
The new collector used 4 MiB and eight bytes respectively.

| Decoded chunked bytes | Baseline slots | First-data slots | Bounded slots |
| ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 0 |
| 1 | 8 | 4,194,304 | 8 |
| 9 in one chunk | 9 | 4,194,304 | 9 |
| 9 in nine chunks | 16 | 4,194,304 | 16 |
| 65,536 | 131,024 | 4,194,304 | 131,024 |
| 4,194,304 | 8,385,536 | 4,194,304 | 4,194,304 |

Each slot holds one byte. The table describes completed requests on
the diagnostic adapter. The [Lean check](#why-check-one-byte-at-a-time)
matched all 24 forced prefixes for the bounded collector.

**What happened under load?** All four full-size chunked starts with
the bounded collector missed the 10% quiet growth limit. The later
quiet readings were 41.8% to 50.1% above the first. Across all eight
matched full-upload comparisons the candidate lowered observed peak
memory seven times against the baseline and zero times against the
first-data build. One comparison with first-data tied. Its small GET
p99 reached 108.02 ms on rotating chunked connections.

| 14 starts per build | Baseline | First | Bounded |
| --- | ---: | ---: | ---: |
| Quiet growth misses | 14 | 4 | 12 |
| Observed peak above startup plus 64 MiB | 0 | 0 | 0 |
| Highest reading, KiB | 66,400 | 41,756 | 60,520 |
| Counted successes | 34,238 | 43,282 | 42,974 |
| Upload refusals | 268 | 216 | 255 |
| Slowest timed small GET, ms | 387.07 | 1,144.02 | 745.63 |

All 120 periods returned every byte of credit. Every steady client
progressed. Across 120,494 checked successes there were zero recorded
traffic errors. Both live commands exited 1. All 30 misses were in
quiet growth. The longest gap between memory readings was 515 ms.
Peaks between samples could escape observation.

CPU fell in five of eight full-upload pairs against baseline and
three of eight against first. Both tiny starts cost more CPU on
bounded than on either control. Mixed results varied sharply. The
bounded binary finished 14,553 and 25,253 requests in successive
starts. Driver runnable queue delay totaled 1,286 and 835 ms.
The aggregate delay cannot explain individual slow requests.

The [previous mixed comparison](../) recorded two baseline peak
misses and fewer completions with first. This time the same binaries
stayed under the observed peak limit and first completed more requests
in total. Keep both series. The reversal rules out a reliable speed
claim from these runs.

## Why can a higher final reading pass?

Two starts of the **same bounded binary** did the same work on the
same number of persistent connections. Each processed nine waves of
eight fixed-length uploads. Here are the [quiet readings](samples.csv)
after each group of three waves.

| Start | First KiB | Second KiB | Third KiB | Growth | 10% limit |
| --- | ---: | ---: | ---: | ---: | --- |
| 2 | 36,292 | 37,644 | 37,644 | +3.7% | Pass |
| 3 | 23,940 | 33,544 | 33,544 | +40.1% | Miss |

The passing process ended **4,100 KiB higher**. It also started the
comparison 12,352 KiB higher. Both grew between readings one and two,
then held the same value for one more reading. Under rotating uploads
the final readings were just 4 KiB apart, yet only one passed.

A percentage measures change since the first quiet sample. It cannot
by itself tell us how much memory a deployment needs or whether repeated
traffic will eventually reach a stable level. Keep the original growth
and peak limits. A follow-up should track the size and frequency of
later increases after a matched amount of work.

## Why check one byte at a time?

The length under [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
is known for each chunk. The handler can learn the final length of the
whole body only after decoding it. The admission policy charges the
configured limit up front. Three collectors use that same policy and
transfer the request to the application.

| Collector | First content | When more space is needed |
| --- | --- | --- |
| [Baseline](../../../../../../src/rattle/src/request_body.rs#L90) | Append the available bytes | Let the vector grow |
| [First](../first.patch) | Request all charged space | The payload must fit |
| [Bounded](growth.patch) | Use the known length for fixed bodies, start small for chunked | For chunked input request the larger of 8, twice the old capacity and the new length, capped at the charge |

The [earlier control](../) showed that allocating the entire charge
could help full-size requests at the cost of tiny ones. The
[pool experiment](../../pool/) drew on the distinction between
connection buffers and application ownership in
[Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1874-L1895).
Here every application owns its input. No pool or worker barrier is
involved. Only native Rattle ran in this experiment.

**A nine-byte example.** If nine bytes arrive together, a nine-byte
vector fits. Nine one-byte chunks require eight slots first, then
sixteen. With a 4 MiB grant both capacities satisfy the broad bound.
Changing sixteen to nine in the latter result passes that bound and
fails the [exact comparison](test_capacity.py).

[Growth.lean](Growth.lean) proves that the model preserves all decoded
bytes for every segmentation that fits the grant. The empty vector
has zero capacity. For a positive length `n` the model establishes

```text
max(n, min(grant, 8)) ≤ capacity ≤ min(grant, max(8, 2 × (n − 1)))
```

When growth occurs, the previous capacity was strictly smaller than
the new length. The last growth therefore doubled at most `n − 1`.
The controls show that ordinary doubling can exceed the grant, and
reserving the entire grant can exceed the small-input bound.

`Growth.nativeTarget` checks a transcription of the native arithmetic,
including saturated multiplication and the additional slots passed to
`reserve_exact`. Lean assumes successful exact reservations. The
[decoder](../../../../../../src/rattle/src/request_body.rs#L48)
limits each callback to the current chunk. That link is by inspection.
Native Rattle checked the builds. There is no end-to-end proof of the
allocator, the callback or the memory of the running process.

The [diagnostic adapter](../capacity.patch) reports final capacity.
[Twenty sizes](capacity.csv) include boundaries near 8 KiB, 40,000
bytes, half the grant and the grant. A [second series](prefixes.csv)
forces one-byte chunks at 24 lengths. Each length is a fresh request.
The replay executes Lean and compares the exact final capacity of
each bounded chunked request against its prediction. Each build also
receives the fixed-length equivalent and a checked successor after every
upload. These checks cannot see temporary allocations or peak RSS.

## How to rerun

From the repository root with the [pinned tools](../../../../../../docs/guide.md#toolchains),
replay the recorded observations and both kinds of controls.

```sh
dir=bench/soak/rattle/worker_recovery/allocation/bounded
pkg=bench.soak.rattle.worker_recovery.allocation.bounded
python -B -m "$pkg.capacity" --check "$dir"
python -B -m "$pkg.replay" "$dir"
python -B -m unittest "$pkg.test_capacity" "$pkg.test_replay"
lean -DwarningAsError=true "$dir/Growth.lean"
```

For a fresh run, build three timed binaries and three separate capacity
adapters. Use a new output directory.

```sh
for kind in baseline first bounded
do
    for suffix in "" "-cap"
    do
        tree="../growth-$kind$suffix"
        git worktree add --detach "$tree" 41b1e566
        case "$kind" in
            first) git -C "$tree" apply "$PWD/$dir/../first.patch" ;;
            bounded) git -C "$tree" apply "$PWD/$dir/growth.patch" ;;
        esac
        if test -n "$suffix"
        then
            git -C "$tree" apply "$PWD/$dir/../capacity.patch"
        fi
        (cd "$tree/src/rattle" && bazel build --lockfile_mode=error :soak)
    done
done
base=../growth-baseline/src/rattle/bazel-bin/soak
first=../growth-first/src/rattle/bazel-bin/soak
bounded=../growth-bounded/src/rattle/bazel-bin/soak
out=../growth-results
python -B -m bench.soak.rattle.worker_recovery.fixed_length.routes "$base" "$first" "$bounded"
for variant in "$first" "$bounded"
do
    python -B -m bench.soak.rattle.worker_recovery.resident.checksum "$base" "$variant"
done
full=0
extra=0
python -B -m "$pkg.measure" "$base" "$first" "$bounded" "$out" || full=$?
python -B -m "$pkg.measure" "$base" "$first" "$bounded" "$out/extra" --extra || extra=$?
set -- ../growth-baseline-cap/src/rattle/bazel-bin/soak \
       ../growth-first-cap/src/rattle/bazel-bin/soak \
       ../growth-bounded-cap/src/rattle/bazel-bin/soak
python -B -m "$pkg.capacity" "$@" > "$out/capacity.csv"
python -B -m "$pkg.capacity" --prefixes "$@" > "$out/prefixes.csv"
python -B -m "$pkg.capacity" --check "$out"
python -B -m "$pkg.replay" "$out"
test "$full" = 0 && test "$extra" = 0
```

The recorded builds used the audited Bazel action graph at
[41b1e566](https://github.com/davidfowl/wirelab/commit/41b1e566).
We ran the native actions on memory-backed storage with the pinned
compiler, cached standard library and eight shared components. All
six executables matched their verdicts. The baseline and first-data
hashes match the previous experiment in both adapter roles.

Linux denied network namespace creation. We used ephemeral loopback
ports under a shared four-CPU quota. Timed processes ran one at a time.
Short development runs cannot qualify a release under sustained load.
The live commands signal missed limits with exit 1. Replay preserves
the failures while checking the records for consistency.

## Results by process

We kept the [previous workloads](../#how-to-read-the-measurements),
64 workers, 32 MiB admission limit and two-second small GET deadline.
In each scenario we started fresh processes in the order baseline,
first, bounded, bounded, first, baseline. Each cell lists the two
readings in execution order. Match the first reading with the first
reading in the other rows, and likewise for the second.

[Full attempts](attempts.csv) contain equal request counts. Three
periods of three [waves](waves.csv) each give 324 counted successes
per start. Compare total server CPU before rounding. The table divides
it by successes, including setup and shutdown in the numerator.
The p99 column is the worst period p99 for small GETs. With only 20
or 60 timed GETs per period in count-driven traffic this is the maximum.

[Extra attempts](extra/attempts.csv) cover tiny and paused uploads,
then two five-second mixed offers per start. The mixed work count
depends on scheduling. The [extra samples](extra/samples.csv) keep
server CPU, driver thread CPU and runnable queue delay separate.
Do not use the mixed totals for a throughput ranking.

| Work | Build | Quiet growth % | Peak KiB | Server µs/success | Small GET p99 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| fixed keep | baseline | 86.8 / 38.4 | 49,688 / 39,180 | 9,711.5 / 7,009.6 | 38.07 / 31.72 |
| fixed keep | first | 3.9 / 5.0 | 37,640 / 29,440 | 11,425.5 / 6,262.7 | 45.84 / 21.49 |
| fixed keep | bounded | 3.7 / 40.1 | 37,644 / 33,544 | 10,913.7 / 8,838.8 | 11.72 / 22.74 |
| fixed rotate | baseline | 21.6 / 37.3 | 52,236 / 54,024 | 6,931.8 / 8,503.7 | 24.55 / 32.29 |
| fixed rotate | first | 1.8 / 1.5 | 37,636 / 37,640 | 6,667.1 / 7,285.2 | 15.11 / 18.4 |
| fixed rotate | bounded | 1.5 / 30.4 | 37,644 / 37,640 | 6,864.0 / 6,324.6 | 18.87 / 27.42 |
| chunks keep | baseline | 11.7 / 54.6 | 52,900 / 44,732 | 4,818.6 / 7,663.7 | 16.8 / 21.24 |
| chunks keep | first | 17.1 / 5.0 | 37,636 / 29,440 | 7,461.1 / 4,713.4 | 43.94 / 20.75 |
| chunks keep | bounded | 47.1 / 50.1 | 38,800 / 40,364 | 5,690.1 / 4,891.6 | 8.83 / 13.3 |
| chunks rotate | baseline | 59.4 / 49.3 | 45,300 / 51,704 | 8,874.4 / 8,517.9 | 14.89 / 20.07 |
| chunks rotate | first | 19.1 / 2.0 | 29,436 / 29,440 | 6,672.6 / 5,267.2 | 16.03 / 11.47 |
| chunks rotate | bounded | 41.8 / 47.0 | 47,144 / 41,124 | 7,707.3 / 7,736.3 | 28.8 / 108.02 |
| tiny | baseline | 28.9 / 29.6 | 5,008 / 5,028 | 1,822.8 / 1,303.0 | 28.35 / 13.55 |
| tiny | first | 29.3 / 29.5 | 5,028 / 5,036 | 1,711.7 / 1,144.9 | 13.54 / 31.55 |
| tiny | bounded | 29.1 / 29.6 | 5,016 / 5,032 | 3,444.8 / 2,175.1 | 55.22 / 24.36 |
| partial | baseline | 29.8 / 61.5 | 31,036 / 32,792 | 13,147.2 / 7,179.0 | 24.77 / 13.44 |
| partial | first | 3.1 / 3.1 | 37,828 / 37,828 | 10,311.6 / 12,388.0 | 28.44 / 29.04 |
| partial | bounded | 14.9 / 25.4 | 36,224 / 38,272 | 10,505.9 / 7,122.9 | 27.9 / 22.13 |
| mixed | baseline | 11.4 / 14.9 | 66,400 / 65,200 | 1,204.3 / 1,931.1 | 92.75 / 107.63 |
| mixed | first | 4.8 / 1.8 | 37,956 / 41,756 | 978.5 / 1,171.6 | 53.71 / 123.39 |
| mixed | bounded | 16.7 / 13.6 | 54,964 / 60,520 | 1,425.9 / 829.5 | 199.37 / 40.52 |
