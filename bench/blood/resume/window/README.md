# Can a Blood worker reuse the receive buffer for a full head?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [One-byte probe](../full/) · [Connection policy](../../../../spec/CONNECTIONS.md)

**Keep the shipping listener unchanged.** A reusable buffer saved a
receive in the 17-byte continuation tests. The first allocation was
expensive, the short traces charged more heap overall and the ordinary
GET results failed to establish a gain. Both builds here are experiments.

## What does the worker own?

The [previous probe](../full/) keeps a full partial head at its current
capacity when a read finds no data. It pays 72 bytes per attempt and
reads at most one byte before growing the connection buffer. The
[alternative](build.py) moves one reusable byte buffer from the worker
into a visit and back. The saved prefix and parser position still travel
with the connection. See the [pinned nginx parser comparison](../../../../tests/server/partial_heads/cursor/)
for the decision to save position across waits. Only Blood ran here.

| State on entry | Next operation |
| --- | --- |
| Space available or capacity under 4 KiB | Use the previous direct path |
| Full, at least 4 KiB | Reset the worker buffer length. Ask for up to the smaller of the full capacity and 8 KiB |
| No data available | Save the same prefix without enlarging it |
| Positive receive | Append exactly the returned bytes to the connection buffer |
| EOF | Follow the existing incomplete-head decision |

Each warmed worker can keep 8 KiB of logical space until it exits.
Eight workers can retain 64 KiB plus allocator overhead. Shutdown can
use a separate temporary buffer while finishing an upload. Even visits
that never fill the head move the buffer descriptor. Clearing resets
length without erasing storage.

[RFC 9112 §2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
describes the message and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered responses. Allocation, deadline and prompt-service
targets are local.

## Where did the allocation go?

The driver waited for an exact saved prefix at one byte short, full,
then one or 17 bytes past full. It verified an echo of `xyz` and a
pipelined GET in order. The [forward](first.jsonl) and [reverse](reverse.jsonl)
schedules checked 48 replies. Each of the [four half-closes](eof.jsonl)
at 4 or 8 KiB produced 400 and close.

| Full prefix | Parked capacity, both | Empty receive charge, probe | Window, new or growing / warm | Positive receives on +17, probe → window |
| ---: | ---: | ---: | ---: | ---: |
| 2,048 B | 4,096 B | 4,104 B | 4,104 / 4,104 B | 1 → 1 |
| 4,096 B | 4,096 B | 72 B | 4,104 / 0 B | 2 → 1 |
| 8,192 B | 8,192 B | 72 B | 8,200 / 0 B | 2 → 1 |

At the larger cuts the window copied 17 bytes instead of one. Both
grew the destination on progress, even for +1. Guest and slot sizes
stayed at 368 and 376 bytes. Summing receive charges (cut index 16,
zero-based) over the four larger cases gives 82,560 bytes for the probe
in either order and 94,288 forward or 90,184 reverse for the window.
Starting at 8 KiB skipped the 4 KiB allocation. These are cumulative
charges inside the measured receives. They exclude other operations.
The last three window fields give capacity entering and leaving a visit
and bytes staged. Different workers may resume a connection.

[Lean](Window.lean) proves preservation on zero, exact concatenation
including the unread suffix, at most twice the original length after
one eligible append and an 8 KiB ceiling on the largest request over
any number of visits. It assumes correct length reset and receive
contents. The [native test](bridge.py) extracts the generated decision
and offer arithmetic, substituting used bytes plus spare for capacity.
All 27 points matched. Capping the offer at one changed six points.
Excluding 4 KiB changed one. These checks leave the transport, compiler,
allocator and scheduling outside the proof. TCP can split the 17 bytes.

## Does that help a busy listener?

Each [shared](shared.jsonl.gz) and [split](apart.jsonl.gz) placement
ran eight balanced rounds per workload. Each round launched each binary
twice. In the inherited report `copy` and `repeat` mean probe, while
`cursor` and `cursorRepeat` mean window. Each percentage is the median
over rounds of the ratio of the two window measurements summed to
the two probe measurements summed, minus one.

| Window vs probe | Shared CPUs 0,1 | Caller 0, listener 1 |
| --- | ---: | ---: |
| Fragmented server CPU per reply | −0.93% | −3.72% |
| Server CPU through the last partial wave | +0.38% | +1.58% |
| Server PSS after sending 4,096 bytes per peer | −0.24% | +0.52% |
| Server PSS after 4,113 bytes | +0.40% | +0.11% |
| Server PSS after replies | −2.43% | −2.29% |
| Prompt server CPU per GET | −1.30% | +1.29% |
| Prompt GET/s | −0.07% | −2.34% |
| Prompt p99 latency | +5.65% | −3.29% |
| Prompt end PSS | 0.00% | +0.24% |

* Four clients warmed up with 20,000 requests then timed 40,000 per
  launch, 2,560,000 measured GETs total. On separate CPUs, the two
  probe launches had median costs of 9.316 and 9.539 µs/GET versus
  9.580 and 9.313 for the window. In each placement both window runs
  beat both controls on throughput in one round and lost in one.
* Each fragmented launch sent 66 waves to 160 peers, checked a prompt
  reply per wave and finished each peer with an echo and GET. All
  24,704 replies passed. The slowest of 4,224 probes took 45.58 ms
  against a one-second limit. The client records fan-out, probe time
  and wake delay separately. Server CPU uses the process clock.
  A 5 ms pause after each probe cannot establish a server read boundary.
* The [plain listener checks](guards.log) covered 130 splits, fresh
  service 29 ms from starting 160 partial heads, a maximum 73 ms wait
  alongside 32 trickling clients and the original deadline check.

A useful next test would count full-buffer misses **per worker** on the
shipping path under sustained traffic. That frequency determines how
often reuse could repay its cold allocation. This comparison establishes
neither a win over the shipping build nor completion of #291.

## Repeat

Use a full Git checkout on Linux x64 with Blood 0.0.19 (5e13f0cd),
Lean 4.19.0, Python 3.12.14 and Go 1.27.5. The build uses the same
9f587a2d pin as [the previous comparison](../full/). Blood files were
identical at cd8f8971. Replay reads the bundled results. The bridge
requires both native toolchains. Keep temporary trees outside Git.

```sh
source env.sh
export TMPDIR=$(mktemp -d /tmp/worker-window.XXXXXXXX)
out="$TMPDIR/results"
mkdir "$out"
m=bench.blood.resume.window
python -B -m "$m.replay"
python -B -m unittest "$m.test_window" bench.blood.resume.full.test_full bench.blood.resume.lazy.test_lazy
python -B -m "$m.bridge"
for arm in probe window; do
    python -B -m "$m.build" "$out" "$arm"
    python -B -m "$m.build" "$out" "$arm" --plain
done
python -B -m tests.server.partial_heads.client "$out/load"
```

For fresh observations reserve loopback port 18097 and run sequentially
on an isolated host. This host denied namespaces so the runs held an
exclusive timing lock. The plain builds passed six native tests each.
Check and lint reported unused effects. Keep the original samples when
comparing other builds, worker assignments or segmentations.

```sh
taskset -c 0 python -B -m "$m.run" "$out" first > "$out/first.jsonl"
for mode in reverse eof; do
    taskset -c 3 python -B -m "$m.run" "$out" "$mode" > "$out/$mode.jsonl"
done
taskset -c 3 python -B -m "$m.run" "$out" guards > "$out/guards.log"
for mode in shared apart; do
    python -B -m "$m.run" "$out" "$mode" > "$out/$mode.jsonl"
done
python -B -m "$m.replay" "$out"
```

Replay requires the recorded binary identities and read pattern.
Reviewer `allocation_review` reproduced the checks at 2cc1afdb in a
separate checkout. Using the same binaries, a fresh reverse run matched
all 12 rows byte for byte. The review caught an assumption about worker
history between launches. The revised EOF check validates each window
independently. A regression permits a different worker but rejects
unexplained growth. The 128 timed launches have one collection only.
