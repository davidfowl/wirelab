# Does reserving space on the first byte help?

[Worker memory #257](https://github.com/davidfowl/wirelab/issues/257) · [Driver](measure.py) · [Capacity check](capacity.py) · [Replay](replay.py) · [Model](First.lean)

**Keep the ordinary implementation.** Reserving the full charge on
first data lowered peak resident memory in all eight full-upload pairs.
CPU per success fell in seven pairs. But the change requested 4 MiB
for even a one-byte chunked upload. It also completed fewer requests
and had higher small GET p99 in both mixed comparisons.

| Across 14 process starts each | Ordinary | First data |
| --- | ---: | ---: |
| Quiet RSS growth above 10% | 14 | 7 |
| Peak above startup + 64 MiB | 2 | 0 |
| Periods returning all credit | 40/40 | 40/40 |
| Successful responses counted | 48,367 | 36,673 |
| Upload refusals | 233 | 235 |
| Traffic errors | 0 | 0 |
| Slowest timed small GET, ms | 274.95 | 431.88 |

**Could other clients progress with the budget exhausted?** Yes.
In all 12 paused periods, twenty clients completed forty responses
between them while the eight uploads occupied all 32 MiB of credit.
Eight new uploads received the expected empty 503 and EOF each time.
All 96 admitted bodies finished with the right length and checksum.
The following GET succeeded on every original upload connection.

**Did the memory saving come for free?** The mixed runs completed
45,199 successes on the ordinary build and 33,505 on the candidate.
The ordinary peaks exceeded their limits by 4,468 and 6,208 KiB.
The candidate stayed under both ceilings, yet one run grew 15.5%
after the first quiet reading. Driver scheduling delay totaled
1.05 and 1.46 seconds in the ordinary starts and 1.06 and 1.45 seconds
in the candidate starts. These totals cannot assign individual delays
to the server. The longest sampler gap was 284 ms.

**Next check.** Keep the same ownership and admission policy. Grow
small chunked bodies incrementally, then cap growth at the charge when
the next geometric increase would overshoot it. Compare against both
builds with identical counts and sizes before repeating mixed load.
Measure final capacity and process memory separately. Preserve all
cold starts, including the four tiny runs that missed the relative
limit while peaking below 5 MiB.

## Results by start

Each cell gives the two starts for that build in execution order.
Compare the first baseline with the first candidate and the second
baseline with the second candidate. Both live commands exited 1.
The [replay](replay.py) retains the misses.

| Work | Build | Quiet growth % | Peak KiB | Server µs/success | Small GET p99 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| fixed keep | baseline | 58.4 / 38.6 | 41,488 / 40,976 | 6,966.1 / 6,224.9 | 11.05 / 14.36 |
| fixed keep | first | 4.0 / 34.3 | 37,636 / 37,636 | 6,520.4 / 9,211.0 | 20.46 / 47.01 |
| fixed rotate | baseline | 30.9 / 29.0 | 51,456 / 57,376 | 7,549.8 / 6,446.7 | 30.77 / 11.2 |
| fixed rotate | first | 1.7 / 14.5 | 37,640 / 37,640 | 5,082.9 / 6,097.1 | 26.3 / 16.25 |
| chunks keep | baseline | 29.3 / 37.2 | 42,716 / 43,180 | 6,025.6 / 5,885.5 | 20.95 / 12.34 |
| chunks keep | first | 5.0 / 4.4 | 29,436 / 33,540 | 5,271.7 / 4,920.5 | 13.51 / 11.33 |
| chunks rotate | baseline | 40.5 / 18.9 | 46,868 / 45,084 | 6,606.2 / 8,336.0 | 11.58 / 16.47 |
| chunks rotate | first | 18.9 / 16.2 | 29,440 / 33,536 | 6,340.4 / 4,836.4 | 23.7 / 10.37 |
| tiny | baseline | 29.6 / 29.4 | 5,028 / 5,032 | 3,293.3 / 562.3 | 30.28 / 5.42 |
| tiny | first | 29.5 / 29.5 | 5,036 / 5,040 | 1,454.4 / 1,643.3 | 14.83 / 14.31 |
| partial | baseline | 42.5 / 26.4 | 40,684 / 43,876 | 4,931.0 / 8,627.8 | 15.77 / 26.9 |
| partial | first | 2.9 / 3.0 | 37,812 / 37,828 | 7,740.1 / 6,498.3 | 22.92 / 14.79 |
| mixed | baseline | 21.5 / 20.2 | 71,544 / 73,288 | 932.4 / 1,161.5 | 45.97 / 58.22 |
| mixed | first | 2.9 / 15.5 | 38,808 / 37,160 | 1,367.8 / 1,258.6 | 71.98 / 67.13 |

## What changed in the server?

The [listener](../../../../../src/rattle/src/lib.rs#L1126) charges the
declared length for a fixed request and the configured limit for a
chunked request. Both builds keep that policy, the same handler and
the same response. The handler takes ownership of the request. There
is no pool, worker barrier or streaming callback in either timed build.

* **Baseline** grows the vector as the decoder supplies data.
* **First** requests space for the entire charge when the decoder first
  supplies content. [This patch](first.patch) changes only the collector
  and its call site. A zero chunk can end the body immediately
  ([RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)).
  An empty upload never triggers the reservation.

[Go separates its connection from reusable I/O buffers](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1874-L1895).
That source comparison informed the [borrowing experiment](../pool/).
The earlier [fixed-only change](../fixed_length/) left chunked growth
alone. The [admission-time change](../burst/) reserved even for empty
chunked requests. The [zero-slot control](../turnover/#did-reuse-itself-reduce-the-peak)
left open whether a simpler allocation change could help. This run
compares only the two native Rattle builds.

### How much space did one request own?

Two separate [diagnostic adapters](capacity.patch) report final vector
capacity with the decoded length and checksum. Each ran all ten cases
on one connection with a checked successor after every upload. These
are [observations](capacity.csv) in byte slots. The allocator and the
decoder's read boundaries can change them.

| Decoded bytes | Fixed baseline | Fixed first | Chunked baseline | Chunked first |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 0 | 0 |
| 1 | 8 | 1 | 8 | 4,194,304 |
| 40,001 | 65,320 | 40,001 | 65,276 | 4,194,304 |
| 65,536 | 130,640 | 65,536 | 131,024 | 4,194,304 |
| 4,194,304 | 4,194,304 | 4,194,304 | 8,385,536 | 4,194,304 |

Admission credit, vector capacity and resident pages answer different
questions. A one-byte chunked request costs 4 MiB of credit on **both**
builds. First also asks the allocator for 4 MiB. Untouched pages may
never become resident. Final capacity cannot tell us how many allocations
occurred or how long old pages survived. An implementation could even
allocate at admission and drop that vector before the snapshot.

### What did Lean prove?

[First.bounded](First.lean) compares the fold over decoded slices with
a reference defined on the concatenated bytes. For any prefix that fits
the charge, the payload is unchanged. The model requests no storage
before the first byte and makes exactly one request for the charge
after it. Moving that request to admission preserves the payload on
empty input and breaks the call count. See `First.eager`.

The [native step](../../../../../src/rattle/src/request_body.rs#L48)
returns before invoking the callback on a terminal chunk and rejects
an empty read while data is due. The caller starts with a fresh vector.
Those are the connections to the model by inspection. Lean assumes a
correct decoder, sufficient charge, successful allocation and no
overflow. Rattle checked the native build. Neither check establishes
the allocator's behavior or a bound on process memory.

## How to read the measurements

Every workload starts a new server four times in baseline, first,
first, baseline order. Pair starts 0 with 1 and 3 with 2. The server
has 64 workers and 32 MiB of upload credit. Every period starts with
new connections. There is no discarded warmup.

* **Keep and rotate** repeat [three full waves](waves.csv) in each of
  three periods. Eight 4 MiB uploads, twenty independent GETs and eight
  successor GETs count per wave. The rotate case replaces all upload
  sockets between waves after EOF. All twenty other clients and the
  control connection stay on their original sockets.
* **Tiny** uses eight one-byte chunked uploads. Twenty clients each
  complete two echoes. Eight further uploads must get 503 and EOF.
* **Partial** gives four fixed and four chunked uploads a grant. Each
  client sends one content byte and withholds the rest. The same
  forty echoes and eight refusals must finish with zero credit free.
  The prefix is a client observation. A successful drain cannot tell
  us when the server processed the byte. After the uploads resume,
  verify all eight lengths and checksums, then a successor on each
  socket before checking credit. These extra successors and control
  queries are outside the 48 counted successes per period.
* **Mixed** repeats the [existing traffic](../../../run.py) for two
  five-second offers. It includes slow and stalled clients, resets and
  competing uploads. Counts vary with scheduling. Use this workload
  for recovery evidence. It cannot establish a throughput ranking.

The original limits apply per process. The highest later quiet RSS
must be at most 110% of the first. The peak must stay within startup
RSS plus 64 MiB, including the in-flight samples. Readings can miss
shorter peaks. Every steady client must progress. Each timed small GET
has two seconds. Credit must recover and quiet socket and thread
counts must stay within their first reading.

[Full samples](samples.csv) and [additional samples](extra/samples.csv)
separate server and client CPU, driver thread CPU and runnable queue
delay. Client latency includes scheduling. Only partial rows have
pause readings. Zeroes elsewhere in those columns mean inapplicable.
[Full](attempts.csv) and [additional](extra/attempts.csv) process CPU
include setup, control requests and shutdown. Divide by checked
successes within the same workload. The p99 column takes the worst
period p99 for each start. At 20 or 60 timed echoes per period that
is the maximum.

## Reproduce

From the repository root with the [pinned tools](../../../../../docs/guide.md#toolchains),
replay the saved runs and check the model.

```sh
dir=bench/soak/rattle/worker_recovery/allocation
pkg=bench.soak.rattle.worker_recovery.allocation
python -B -m "$pkg.replay" "$dir"
python -B -m unittest "$pkg.test_replay"
lean -DwarningAsError=true "$dir/First.lean"
```

Build the measured revision in four disposable worktrees. Use a new
directory for results. The live measurements return failure on any
miss. Run both commands and retain both exit codes. Replay checks
consistency and preserves the recorded failures.

```sh
for kind in base first cap capfirst
do
    git worktree add --detach "../allocation-$kind" cc3e3b0d
done
for kind in first capfirst
do
    git -C "../allocation-$kind" apply "$PWD/$dir/first.patch"
done
for kind in cap capfirst
do
    git -C "../allocation-$kind" apply "$PWD/$dir/capacity.patch"
done
for kind in base first cap capfirst
do
    (cd "../allocation-$kind/src/rattle" && bazel build --lockfile_mode=error :soak)
done
base=../allocation-base/src/rattle/bazel-bin/soak
first=../allocation-first/src/rattle/bazel-bin/soak
cap=../allocation-cap/src/rattle/bazel-bin/soak
capfirst=../allocation-capfirst/src/rattle/bazel-bin/soak
out=../allocation-results
python -B -m bench.soak.rattle.worker_recovery.fixed_length.routes "$base" "$first"
python -B -m bench.soak.rattle.worker_recovery.resident.checksum "$base" "$first"
full=0
extra=0
python -B -m "$pkg.measure" "$base" "$first" "$out" || full=$?
python -B -m "$pkg.measure" "$base" "$first" "$out/extra" --extra || extra=$?
python -B -m "$pkg.capacity" "$cap" "$capfirst" > "$out/capacity.csv"
python -B -m "$pkg.replay" "$out"
test "$full" = 0 && test "$extra" = 0
```

For this run we audited the Bazel graph and replayed the native actions
on memory-backed storage with the pinned compiler, cached standard
library and eight shared components. All four executables matched
their respective verdicts. Linux denied network namespace creation.
We ran one server at a time on temporary loopback ports under a
shared four-CPU quota. This is a short development experiment.
Separate hosts, sustained load and independent clean builds remain open.
