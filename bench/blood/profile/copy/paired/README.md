# Does shortening the critical section reduce waiting?

**Yes for entry to this mutex under concurrent load. The end-to-end
result remains uncertain.** [Earlier runs](../) restarted the process
between variants and reversed the apparent benefit. Here the same
Blood process serves all eight windows of a comparison.

## Where the time moved

A, C and D copy the same immutable 64 KiB into the response inside
a mutex. B takes the same mutex, checks visibility, releases it and
then copies. Both paths complete the copy before socket writes.
The [diagnostic build](observed.blood.in) reads a monotonic clock just
before acquisition, on entering and leaving the callback, and after
release and any remaining copy. No counter update runs under the mutex.

| Senders | Path | Mean entry ns | Range of entry means ns | Mean inside callback ns |
|---|---|---:|---:|---:|
| 1 | A, C, D | 48 | 38–77 | 3,926 |
| 1 | B | 48 | 37–75 | 37 |
| 4 | A, C, D | 2,323 | 186–9,637 | 3,762 |
| 4 | B | 48 | 37–58 | 30 |

Ranges cover the two-window mean for each launch and label, with
four launches per sender count. A, C and D share an implementation.
They show how much that implementation can vary. With four senders
even the smallest inside-copy entry mean exceeded the largest outside
one. With one sender the ranges overlap. Entry time includes the mutex
operation, scheduling and clock costs. It cannot distinguish spinning,
sleeping and preemption. These [diagnostic counts](observed.jsonl) include
warmup and have no throughput or per-request latency measurements.

## Can a client tell?

The table uses the [ordinary build](alternate.jsonl) without the probes.
Each number subtracts the mean of two windows from the mean of two
others **on one process**. Negative B−A means the shorter critical
section cost less. D−C repeats that calculation with identical code.
P99 differences use window percentiles, without pooling requests.

| Senders | Order | CPU B−A µs/GET | CPU D−C µs/GET | p99 B−A µs | p99 D−C µs |
|---:|---|---:|---:|---:|---:|
| 1 | ABBACDDC | −32.64 | +23.07 | −820 | +261 |
| 1 | DCCDBAAB | −125.71 | +4.83 | −758 | −445 |
| 1 | BAABDCCD | −45.55 | −24.49 | −346 | −362 |
| 1 | CDDCABBA | +7.13 | +10.68 | +388 | −219 |
| 4 | ABBACDDC | −26.36 | −18.91 | −879 | +46 |
| 4 | DCCDBAAB | −3.21 | +26.34 | +362 | +416 |
| 4 | BAABDCCD | +3.50 | −8.06 | −622 | −444 |
| 4 | CDDCABBA | −13.54 | −5.23 | −800 | −442 |

At four senders CPU and p99 each improved in three of four launches,
but only two improved on both. The control swung by hundreds of
microseconds. At one sender CPU varied widely even with nearly
identical mutex entry costs. The end PSS contrasts were zero within
each process. This experiment cannot estimate peak memory or allocation
counts.

[Keep the mutable store unchanged](https://github.com/davidfowl/wirelab/issues/297).
Its key lookup and copy share a lock. A real change would need to keep
the chosen version alive while another request replaces the value.
The experiment uses immutable bytes and a visibility flag that stays
true. It does not establish that lifetime property or explain the
full gap to nginx.

## Controls

- [Schedule](run.py). Four open connections, one or four concurrent
  senders, eight server workers. Each window starts a fresh client and
  warms up with 1,000 GETs before measuring 5,000. Every label occupies
  each position once per sender count. The two balanced blocks cancel
  linear drift by position. [Tests](test_paired.py) show how a brief
  slowdown can mimic an effect while leaving the other block flat.
- A single client executable checked status, length and every byte in
  both series. The ordinary build ran 320,000 timed GETs plus warmup.
  The diagnostic build counted 384,000 callbacks, including warmup.
  There were 49–52 replacement connections per timed window. The
  [CPU brackets](../../#what-we-measured) include replacement. The
  exchange percentiles exclude replacement and client queueing.
- The Blood handler trait is pure. A [temporary build](build.py)
  passes a clock callback from the listener to a diagnostic handler.
  That handler repeats the selection logic. It records each interval
  and counts outside copies. The driver reads and clears counters only
  between complete windows. Replay rejects a wrong count, mixed builds
  or a missing window. Different code generation and probes can perturb
  timing. The ordinary and diagnostic processes are independent.
- Identical bodies could conceal a selector that always chooses A.
  A [controlled change](sentinel.py) makes only the ordinary inside
  copy return 404. The native host returned 404 for A, C and D and the
  entire 64 KiB twice for B on the same connection. This checks the
  selected branch at the HTTP boundary. It cannot prove the exact
  scheduling of the compiled code.

## Reproduce

From the root, run the offline tests and replay.

```sh
m=bench.blood.profile.copy.paired
python -B -m unittest "$m.test_paired"
python -B -m "$m.check"
```

Use the [same Linux toolchain, CPU assignment and isolated loopback](../../#reproduce).
The timed host used the two-member Blood workspace. A separate full
workspace build passed the [original pipeline controls](../smoke.py).
Run the two captures sequentially with exclusive access to the test host.

```sh
source env.sh
job=$(mktemp -d)
pkg=bench/blood/profile/copy/blood
mkdir -p "$job/mini"
cp --parents src/blood/*.blood "$pkg"/*.blood "$job/mini"
echo "Workspace { members: [\"src/blood\", \"$pkg\"] }" > "$job/mini/workspace.blood"
(cd "$job/mini/$pkg" && blood check && blood build -o "$job/alternate")
python -B -m bench.blood.profile.copy.build "$job/load"
python -B -m "$m.build" "$job/observed"
python -B -m "$m.build" --sentinel "$job/selected"
python tools/netns.py python -B -m "$m.sentinel" "$job/selected"
python tools/netns.py python -B -m "$m.run" --reply "$job/alternate" --load "$job/load" > "$job/alternate.jsonl"
python tools/netns.py python -B -m "$m.run" --reply "$job/observed" --observed --load "$job/load" > "$job/observed.jsonl"
python -B -m "$m.check" "$job"
```
