# Two segments per large response

## Decision before measuring

On Linux x64 the .NET 11 watcher sends a large response head and
array-backed body together. The connection keeps a two-item segment
array after the first such response. Test replacing that array and
the wrapper's repeated list marshalling with two stack iovecs for
one synchronous nonblocking sendmsg call. No change to the portable
path, request processing, scheduling or application in this experiment.

RFC 9112 §§6.3 and 9.3.2 require the entire response in order. For
each positive result discard exactly that many bytes from head ++
body. On EAGAIN keep both suffixes. No pointer may outlive a call.
Check a nonzero body offset and deterministic short sends on both
sides of the head boundary. Reject a shifted body. Check the storage
retained by each writer separately from process memory.

Six shuffled rounds, two copies per mode on each stock Go scale
workload (3 B unused path and 64 KiB, four senders). Keep the earlier
10% CPU rule from [the fixed replies](../../scale/kestrel/fields/replies/).
In **every** round the slower candidate must cost at least 10% less
than the faster stock copy, by more than the stock spread. Keep
client CPU, server CPU, latency, throughput and PSS separate. A loss
or unstable effect argues against the extra platform-specific code.

## Decision

Keep the stock writer. [The controls](controls.txt) found 144 managed
bytes per stock writer plus 56 after the first separate array send.
The private build used 136 bytes in both cases. Even after every one
of 1,000 peers receives a large reply, that would save just 62.5 KiB
assuming one live writer apiece. The CPU evidence does not justify
another platform-specific path.

[All 48 launches](trials.jsonl) completed, with 600,000 warmups and
1,440,000 measured GETs. Each row below is the median of 12 process
samples. CPU and client runnable wait are µs/GET, observed latencies
are µs, server PSS is MiB before, sampled peak and after measurement.

| Reply | Writer | Server CPU | Client CPU | Client wait | GET/s | p50 | p99 | PSS |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 3 B | Stock | 35.12 | 24.94 | 42.72 | 21,410 | 61.45 | 1,972 | 25.56 / 26.00 / 25.95 |
| 3 B | Stack | 21.98 | 19.52 | 28.94 | 31,481 | 58.85 | 1,271 | 25.66 / 26.01 / 25.98 |
| 64 KiB | Stock | 59.13 | 43.80 | 82.93 | 11,310 | 135.60 | 3,282 | 25.06 / 26.24 / 26.21 |
| 64 KiB | Stack | 85.31 | 62.66 | 104.18 | 7,726 | 125.85 | 5,980 | 26.23 / 26.88 / 26.07 |

Pair by round, size and copy. At 64 KiB server CPU changed by
−39.70% to +90.98% with median −13.95%. Even the direction differs
from comparing the two unpaired medians. In **zero of six** rounds
did both stack processes use less CPU than both stock processes.
On the unused path the paired median was −35.21% (range −75.51%
to +119.57%). Three rounds had lower CPU in both copies and just
one passed the margin. The first two identical short stock runs
cost 16.1 and 58.8 µs/GET. Preserve this dispersion. Concurrent builds
shared the host, and the client and server shared two CPUs. A next
test would isolate the cost of marshalling on one thread with a
dedicated receiver before considering another host comparison.

The [Go client](../../scale/main.go) checks status, length, absence
of transfer coding and the full body. It excludes redial from request
latency. A closed loop does less work when the server slows down.
[Process clocks](../../scale/copy_path/run.py) include redials and
client sorting. Client runnable wait sums matched threads and can
overlap. PSS misses peaks between samples and includes unrelated
memory. The [replay](report.py) checks schedule, counters, response
counts, build continuity and all 12 CPU decisions against the
[Lean predicate](../../scale/kestrel/fields/replies/Separation.lean).
No per-call timestamp identifies which syscall incurred the cost.
Consistent hash substitution passes, as [tested](test_report.py).

## Scope and controls

The [response plan](https://github.com/davidfowl/wirelab/blob/7780e93ade2d29589a2a9755e9f2a10ecd697933/src/csharp/Application.cs#L238-L262)
can fit the tiny body inside the head buffer. For a separate array the
[watcher](https://github.com/davidfowl/wirelab/blob/7780e93ade2d29589a2a9755e9f2a10ecd697933/src/csharp/SocketWatch.cs#L436-L481)
already gathers head and body in one call. So the opportunity is list
handling and marshalling. Neither arm flattens 64 KiB or avoids the
kernel copy. This also explains why the [older nginx sendfile
comparison](../../scale/copy_path/) cannot tell us what this costs.

Pinned Kestrel's [SocketSender](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketSender.cs#L20-L92)
uses a separate single-buffer route and clears its reusable list before
pooling. That asynchronous operation can outlive the call. WireLab
can use the stack here only because the actual send is synchronous.
Kestrel's [large chunk test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/ResponseTests.cs#L851-L913)
waits on a slow reader. We separately force a send to suspend. Source
review only, with no upstream tests or production server timing.

[The change](build.py) keeps the nonblocking socket, array checks,
single-buffer fallback, polling and completion code. [Send](Send.cs.in)
pins two slices until sendmsg returns, retries EINTR and preserves
the existing EAGAIN result. It assumes Linux x86-64 msghdr layout,
a stable handle, stable response bytes until write completion and
a valid byte count from the kernel. Other send errors collapse to
a generic socket error. This is a comparison build only.

[Suffix.lean](Suffix.lean) proves the remaining bytes equal the suffix
after dropping the reported count. This uses the arithmetic on lines
478–480 above. It assumes valid slices and a count within the two
segments. No compiled-code or ABI proof. One writer still owns both
memories across any number of attempts. There is no new asynchronous
owner. The existing [watcher model](../../../tla/SocketWatch.tla) covers
scheduling, without modelling vector layouts or native lifetimes.

The [probe](Check.cs.in) uses the measured libraries directly. It
checks one combined write and two 64 KiB bodies at a nonzero offset.
Then it holds the reader until a 6 MiB write is pending with an
8 KiB requested send buffer. Compare every byte, also in a separate
build that sends at most 13 head bytes until the final prefix and
then includes up to 19 body bytes. A shifted-body build skips one
byte and retries the last one. Length alone misses that change.

The four store builds use the transform at 56e5104f. The first
run stopped in the stock probe with a nonintegral
byte count per writer after one constructor warmup. This happened
before testing any body. Codex root independently reproduced the
stock failure in a separate checkout. At 547407da, 1,024 warmups
precede the same 1,024 measured allocations with the same divisibility check. Per-thread
allocation estimates object size assuming no other allocation in the
loop. Inspecting the real writer separately confirms that the same
array remains attached with both elements cleared after each write.
These are managed object costs, excluding stack space and native work.

Codex root recompiled the 547407da probe against the independent
libraries and matched all four outcomes, including the rejected shift
and suspended 6 MiB write. The separate build produced different DLL
hashes. Neither the content fixture nor the Go driver can detect a
256-byte displacement within identical repeated data. The reviewer
also verified the suffix proof, without repeating timings.

## Reproduce

Use .NET 11.0.101 on Linux x64 and Go 1.27.5. This machine denied
network namespaces. The probes used ephemeral loopback and each
timed round held the shared timing lock and the port 18125 lock.
The harness at 547407da uses the same Release JIT host, server GC,
two logical processors and tiering disabled during measurement.
The earlier Native AOT comparison at 6300dd02 is a different workload
environment. These JIT measurements cannot replace it.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.stack_pair
p=bench/csharp/stack_pair
d=$(mktemp -d)
python -B -m "$m.build" "$d/app"
python tools/netns.py python -B -m "$m.control" "$d/app" > "$d/controls.txt"
diff "$p/controls.txt" "$d/controls.txt"
python -B -m bench.scale.copy_path.build "$d/driver"
export DOTNET_TieredCompilation=0
for n in 1 2 3 4 5 6; do
  python tools/netns.py taskset -c 0,1 python -B -m "$m.run" "$d/app" "$d/driver/client" "$n" > "$d/$n.jsonl"
done
cat "$d"/{1,2,3,4,5,6}.jsonl > "$d/trials.jsonl"
python -B -m "$m.report" "$d/trials.jsonl"
lean -DwarningAsError=true "$p/Suffix.lean"
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```
