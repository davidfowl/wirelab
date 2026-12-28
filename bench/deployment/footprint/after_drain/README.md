# What does an empty C# listener keep?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[60 heap snapshots](heap.jsonl) · [Vigil traces](../../../../vigil/traces/previous_peer.trace) ·
[Native AOT and Lean follow-up](native/) · [Scoped handoff](handoff/) ·
[Cleanup after EOF](eof/) · [Reproduce](#reproduce)

**After 1,000 connections, 1,001 disposed sockets were still referenced
by suspended accept loops.** The extra connection installed the response
body with a PUT. The listener had no established peers. All 1,024 slots
had returned to the accept queue.

This happened whether the clients arrived together or four at a time.
The [one-line experiment](clear.patch) released those references in both
orders and reduced the collected managed heap by 472–481 kB. The
experiment changes a local variable in the .NET 11 server. It leaves
the public API and socket disposal order alone.

## How can a disconnected peer still cost memory?

An accepted socket passes through three distinct steps in
[ConnectionSlot](https://github.com/davidfowl/wirelab/blob/3623a499/src/csharp/Server.cs#L101-L154).

1. `Serve` disposes the socket. The OS can release the file descriptor.
2. The [idle slot](https://github.com/davidfowl/wirelab/blob/3623a499/src/csharp/IdleSlots.cs#L80-L90)
   clears `Peer` and its cancellation source. The listener can admit another client.
3. The loop suspends on another accept. The JIT can still save the
   previous value of the local in the suspended method.

```diff
- Socket accepted;
+ Socket? accepted = null;
  try { accepted = await listener.AcceptAsync(accepting); }
```

The [reader](Previous.cs) uses .NET 11 resume metadata to identify
`ConnectionSlot` by method and assembly. It counts distinct disposed
sockets referenced directly by these frames. For 1,001 sockets the
objects themselves account for 112,112 bytes. The whole heap difference
includes more than those objects. We did not assign all reachable
objects to a single owner.

The control is the same count of open peers **after** each workload,
including a run without any traffic. Each loaded host answered one
setup PUT and 2,000 verified GETs. We reversed launch order in round two.

| Capacity | Clients × groups | Stock frames holding a disposed socket | Clear | Collected bytes saved, round 1 / 2 |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 4 × 1 | 5 | 0 | 9,270 / 19,468 |
| 1,024 | None | 0 | 0 | 192 / −384 |
| 1,024 | 4 × 1 | 5 | 0 | 9,018 / 18,892 |
| 1,024 | 4 × 250 | 1,001 | 0 | 473,812 / 471,870 |
| 1,024 | 1,000 × 1 | 1,001 | 0 | 478,446 / 481,026 |

Small differences can include variation in the number of 8 KiB arrays
in the shared pool. No Wire, request or response instances appeared
in these snapshots. One disposed socket sometimes remained elsewhere
in the experimental heap. The observed count of cancellation callback
nodes also varied with concurrency. At 1,024 slots both builds had 2,025
after the simultaneous clients versus 1,029–1,030 after groups of four.
This measurement does not distinguish cached nodes from active callbacks.

### Closing the listener

With 1,024 slots and no client history the collected heap already held
about 1.20 MB. The queued accept operations and corresponding event
arguments alone took 401,408 bytes. Once the owned listener returned
`Drained`, all runs had zero pending accepts, slot objects, slot
closures and named slot frames. The two builds held 237–256 kB after
stopping in the simultaneous-client case. The application process and
shared runtime pools were still running.

[Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/TransportManager.cs#L124-L188)
and [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3454-L3522)
also separate listener shutdown from connection drain. Go's
[connection state test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L4680-L4701)
illustrates why to sample more than the peer count. Source comparison
only. A borrowed listener has a different lifetime.

## What does Vigil establish?

The [model](../../../../vigil/models/previous_peer.vigil) checks one
slot, one disconnect, one rearm and graceful stop. The deliberate
mistake restores admission while keeping the previous reference.
It fails only the proposed `no_previous` memory target. The reference scenarios
explore six states each.

The [replay](report.py) derives marks for all 16 loaded processes from
the three snapshots. All eight stock runs missed the target. All eight
clear runs met it. Ticks 0, 1 and 2 index snapshots. They carry no
elapsed-time information. These observations do not establish a bound
across every schedule, runtime version or Native AOT build.

At [56282883](https://github.com/davidfowl/wirelab/commit/56282883)
`admission_gap_reviewer` independently reproduced the counts and
judgments from the archive. They found that a synthetic trace with
the correct final counts could put stop before rearm and still pass.
The added sequence invariant catches that trace. The early-join
mutant explores eight states. Putting both events in the same model
step hid the mistake, so the mutant places them in separate ticks.
The model cannot order events within a single atomic step.

## Should we ship the change?

**Keep the current server for now.** On [54 separate ordinary JIT
launches](timing.jsonl), resident memory fell most reliably when every
GET used a new connection. The four-client CPU comparison missed the
[original target](https://github.com/davidfowl/wirelab/issues/296).
There is enough variation to leave the size and direction of the CPU
effect uncertain.

Each cell shows medians for stock / initialized local / identical
stock repeat. PSS is the process share of resident pages at the final
client barrier. It excludes kernel socket storage. These processes
never received a forced GC or heap inspection.

| Clients | Server CPU µs/GET | PSS MiB | Client p99 µs | GET/s |
| --- | ---: | ---: | ---: | ---: |
| 4 persistent | 12.30 / 10.75 / 8.78 | 75.64 / 74.22 / 74.27 | 166 / 195 / 183 | 103,696 / 91,288 / 110,029 |
| 1,000 persistent | 11.36 / 12.14 / 11.96 | 52.43 / 52.50 / 52.18 | 196 / 220 / 195 | 74,451 / 65,311 / 73,657 |
| 4 fresh | 132.69 / 144.62 / 153.23 | 57.80 / 54.40 / 58.61 | 1,101 / 1,587 / 1,884 | 10,524 / 9,447 / 9,016 |

Compare each candidate to the mean of the two controls in the same
round. These are medians of six paired changes. The last column counts
rounds in which the candidate used less memory than both controls.

| Clients | CPU | PSS | p99 | Lower PSS |
| --- | ---: | ---: | ---: | ---: |
| 4 persistent | +5.86% | −2.24% | +5.53% | 3/6 |
| 1,000 persistent | −0.35% | +0.04% | −1.03% | 2/6 |
| 4 fresh | −0.21% | −6.76% | +11.24% | 6/6 |

Stock CPU differed from its repeat by up to 79.60% of their mean in
the four-client persistent case. All 7,092,000 GETs passed, including
warmup. There were 1,512,000 measured GETs. Four senders ran in each
case. The persistent launches warmed up for 150,000 GETs and measured
40,000. The 1,000-request limit required 39–41 timed redials with four
clients and none with 1,000. Fresh launches used 10,000 warmup and
4,000 timed GETs with `Connection: close`. The client measures from
starting the write through checking the body. This closed-loop load
has no scheduled start deadline.

## Reproduce

From the repository root on Linux x64 with .NET SDK 11.0.101,
runtime 11.0.1, ClrMD 4.1.745802 and Go 1.27.5, use four CPUs,
server GC and no collector overrides. The builds use runtime async.
Use `python tools/netns.py` for listener commands where possible.
This host denied namespace creation, so the driver used the loopback
port lock. Run timing separately from builds, captures and tests.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint/after_drain
m=bench.deployment.footprint.after_drain

# Replay without a dump.
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants vigil/models/previous_peer.vigil

# Fresh data outside the checkout.
work=$(mktemp -d)
bash "$d/build.sh" "$work/stock" stock
bash "$d/build.sh" "$work/clear" clear
taskset -c 0-3 python -B -m "$m.capture" "$work"
bash "$d/time.sh" "$work"
python -B -m "$m.report" "$work" "$work/observed.trace"
vigil/bin/vigil judge vigil/models/previous_peer.vigil "$work/observed.trace" --unit ms

mkdir -p "$work/consumers"/{stock,scratch}
ln -s "$work/stock/ordinary" "$work/consumers/stock/jit"
ln -s "$work/clear/ordinary" "$work/consumers/scratch/jit"
python -B -m bench.deployment.footprint.idle.session.check "$work/consumers"
```

The [build](build.sh) compares each ordinary library byte for byte with
its diagnostic counterpart. The [timing driver](../accepts/timing.py)
uses `base`, `four` and `repeat` for stock, candidate and stock again.
The [diagnostic host](stop.patch) alone uses the graceful listener and
the collector controls. The [capture](capture.py) samples process-owned
TCP sockets before and after every heap walk. It forces two full
collections before walking non-free objects, which can still include
unreachable objects. Dumps stay in temporary directories. An initial
attempt stopped before completing a row because the dump tool wrote
to the counter stream. The driver now drains that output after the tool
finishes. The archive contains counts, sizes and build digests only.
