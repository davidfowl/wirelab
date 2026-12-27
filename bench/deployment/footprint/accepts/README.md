# Do we need an outstanding accept for every slot?

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) · [Capacity comparison](../) · [Diagnostic captures](heap.jsonl)

**Keep the existing listener.** Limiting socket accepts saved about
397 kB on the collected heap at four open connections. With 1,000
connections the direction reversed between runs. We found no reliable
process memory or CPU advantage. No production code changed.

## Which storage can we remove?

**With 1,000 peers, only 24 slots still need an accept.** Replacing
20 of those waits removes just 7,840 shallow bytes of socket operations
and event arguments before paying for the semaphore. At four peers it
can replace 1,016. That distinction changes where to look for savings.

| Open peers | Pending accepts, stock → limited | Waiting on permits | Collected heap saved, first / reverse |
|---:|---:|---:|---:|
| Ready | 1,024 → 4 | 1,020 | 398,144 / 389,584 B |
| 4 | 1,020 → 4 | 1,016 | 396,864 / 396,656 B |
| 1,000 | 24 → 4 | 20 | 26,112 / −10,376 B |

Each [heap observation](heap.jsonl) uses a new .NET 11 store with the
same 1,024 slots. We force two collections in the disposable
[diagnostic host](../counters.patch). The table subtracts its managed
memory estimate, GC.GetTotalMemory(false), within each order.
[Accepts.cs](Accepts.cs) follows the Linux socket receive queue to each
pending accept (96 bytes) and its distinct callback target (296 bytes).
It separately follows each semaphore's waiter list (88 bytes per node).
Idle cached objects of the same types are excluded from pending counts.
The two queues account for every spare slot in all 12 captures. This
depends on .NET 11 private layouts and quiet snapshots. Shallow counts
exclude continuations, registrations and other linked objects. No
Native AOT inference follows from this ClrMD walk.

## Why separate accepting from serving?

[Kestrel's dispatcher](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/ConnectionDispatcher.cs#L27-L69)
registers the connection and queues execution. Its
[listener failure test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/ConnectionDispatcherTests.cs#L57-L70)
keeps the accept loop observable.
[Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3771-L3804)
starts a goroutine after accepting, and
[TestServerConnState](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L4680-L4701)
distinguishes idle from closed.
[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event_accept.c#L45-L78)
accepts on readiness and has a separate
[keep-alive shutdown test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive_shutdown.t).
These comparisons motivated separate tests for dispatch, reuse and
shutdown. Four permits are an experiment on four CPUs. No upstream
implementation or test ran here.

## Release the permit before calling the handler

The shipping [listener](../../../../src/csharp/Server.cs) registers each
worker before any can accept. A disposable [variant](limit.py) adds a
four-permit SemaphoreSlim *after* the common launch decision. Cancelling
the accept token wakes waiters. On acquisition we recheck stop and drain,
then release in a finally block before retry delay or application code.
The semaphore is disposed after the aggregate wait. Neither the 1,024
slots nor the request, response and idle policies change.

[Progress](Progress/Program.cs) holds 16 handlers until every one enters.
Each socket then serves a second request. Another 16 clients fill the
slots. A 17th queues before stop and the next listener must answer that
same connection. Both generations must drain and all 49 requests must
complete. This passed with and without the limit. Moving release past
the handler stopped at **4 of 16** after ten seconds.

[Accepts.tla](Accepts.tla) starts after successful publication. With
16 slots, four permits and one peer queued per slot, weak fairness of
work means a continuously enabled work step eventually runs. Stop is
optional. With no stop all handlers must enter. After stop, all slots
must finish. Waiting, accepting, held and finished sum to 16. A permit
belongs to an accept or is free. TLC explored 680 distinct states. Late
release violates progress at four held handlers with twelve waiting.
Stranding semaphore waiters deadlocks. Omitting a release on accept
cancellation breaks accounting.

The model checks one wave with interchangeable peers. It treats dispatch
and release as one action and assumes cancellation and handler cleanup
can progress. It omits retry, scheduler timing, refill, generation changes
and the race between a completed accept and stop. It is not a refinement
proof of SemaphoreSlim or the library. The [live startup cases](rollback.py)
separately checked 62 stop, setup failure and held-join schedules with
the existing [publication hooks](../../../../tests/server/shutdown/slot_start/).
The [contract](../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)
is local host policy.

## What did it cost?

[All 54 timing launches](timing.jsonl) use .NET 11 JIT, server GC and
1,024 slots. Compare the unmodified store, the limited copy, and the
identical unmodified binaries again, rotating through every launch order.
Each process serves one PUT then checked three-byte GETs. Four senders
run concurrently on loopback. In the two persistent cases each start
warms 150,000 GETs and measures 40,000. The four-client case redialled
399–401 times per timed start under the 100-request limit. With 1,000
open there were no timed redials. The fresh case adds Connection: close,
warms 10,000 and checks 4,000 timed redials.

Medians of six starts per entry, in **stock / limited / stock again**
order. Process CPU includes user and system time. PSS is Linux process
memory at the final client barrier, excluding kernel socket storage.
Client p99 starts at the write and ends after body verification. It
excludes the next dial, which is included in wall time and throughput.

| Workload | CPU µs/GET | PSS MiB | GET/s | Client p99 µs |
|---|---:|---:|---:|---:|
| Four open | 21.34 / 18.59 / 18.84 | 62.62 / 64.96 / 61.61 | 70,624 / 79,597 / 79,933 | 276 / 246 / 241 |
| 1,000 open | 11.38 / 11.58 / 12.05 | 76.32 / 76.12 / 66.82 | 71,330 / 70,597 / 64,487 | 198 / 188 / 244 |
| Four fresh | 146.57 / 155.94 / 160.88 | 58.64 / 58.89 / 58.71 | 9,666 / 8,822 / 8,495 | 1,369 / 1,799 / 1,982 |

In paired rounds, the limited listener used less PSS than both controls
in zero of six four-client rounds, zero of six 1,000-client rounds and
one of six fresh rounds. It spent more CPU than both controls in one,
two and two rounds respectively. Fresh p99 varied from 42% lower to 60%
higher than the within-round control mean. All 1,512,000 measured GETs
passed (7,092,000 with warmup). All first post-load socket counts matched.
Two readiness dials in the repeat-stock arm had one extra socket in
transition at 100 ms. Both cleared before sending traffic.

Codex address_blood independently reproduced the model and live controls
at 1c4f5764, verified binary digests and replayed the timing and heap
records. The reviewer used the supplied binaries and did not rerun the
measurements. No sustained run, release build qualification or matched
nginx comparison here.

## One failed timing series

[29 completed starts](interrupted.jsonl) precede a socket-count failure
in the unchanged build on the fourth fresh-connection triple. The first
runner discarded the mismatched count. The client waits after redialling
and the handshake can finish before accept. We cannot identify the cause
from that run. The repeat records the first observation and allows the
fresh case up to one second to resample after timing. It keeps the original
PSS reading. The full count is still required. No incomplete triple or
earlier launch contributes to the repeat.

## A failed Linux check

On this host the regular [watch test](../../../../tests/library/csharp/WatchChecks.cs)
passed its managed thread-name response check, then counted **zero**
HTTP watch threads in Linux task names during the blocking test. Both
stock and limited failed twice in alternating order. The initial limited
launch also failed. The cause is unresolved.

A [separate diagnostic](watcher.py) counts entry and exit around the
managed thread bodies. In both copies it saw six live threads, within
the original three-to-six range, while Linux names still gave zero.
With portable I/O both counts were zero. Keep the original check failed.
The candidate passed portable watcher, listener stop, retry, admission
startup, handover and activation checks using its uninstrumented library.

## Reproduce

Linux x64, four CPUs, .NET SDK 11.0.101, runtime 11.0.1, Go 1.27.5,
pinned TLC jar and GNU readelf. The [build](build.sh) uses 8cca392c.
Use a private working directory. The reader deletes temporary dumps.
The only records intended for publication are reviewed aggregate rows.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
dir=bench/deployment/footprint/accepts
m=bench.deployment.footprint.accepts
bash "$dir/build.sh" "$work"
python -B -m "$m.rollback"
python -B -m "$m.model"
taskset -c 0-3 python -B -m "$m.heap" "$work"
taskset -c 0-3 python -B -m "$m.timing" "$work"
python -B -m "$m.report" "$work"
taskset -c 0-3 python -B -m "$m.watcher" "$work"
bash "$dir/public.sh" "$work"  # Linux task-name check failed here
```

For the archived series, run these from the repository root.

```sh
python -B -m unittest bench.deployment.footprint.accepts.test_accepts
python -B -m bench.deployment.footprint.accepts.report
```
