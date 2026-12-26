# Which bytes survive a suspended response write?

[#308](https://github.com/davidfowl/wirelab/issues/308) follows the
[fixed body comparison](../README.md) on
[39e19ae](https://github.com/davidfowl/wirelab/commit/39e19ae8c52ce57b63cf58b0e43159beb3e0af8e).
These are disposable C# builds. The library and its public API stay unchanged.

## What changed when the write had to wait?

A positive fixed body fits in the current read window. The handler selected
by the route can only use a span during its synchronous callback. Its echo
can still need those bytes until the write completes. Keep the original
admission, Continue, BeginPayload and AdvancePayload decisions. The server
holds the buffer and the budget and waits for dispatch before refilling.
Split, chunked and ordinary retainable requests keep their staging path.

[Direct](../direct.patch) passed a new ReadOnlyMemory parameter to
DispatchAsync. Synchronous completion hid a cost. When a write suspended,
the state machine kept a separate slot for that argument, including for
requests where it was empty.

[Reuse](reuse.patch) takes advantage of two disjoint *uses of the slot*.
The borrowed handler finishes before the writer needs the response body.
Assign the response's memory to the same parameter at that point. An echo
already has a view of its input. Reassigning the local never invalidates
the underlying lease. A shared RespondCore applies OneAuthority to both
paths. This is a private implementation choice. No mutable input or pooled
storage is published to an application that can retain it.

Median managed bytes per request with 64 requests per connection,
[216 measured batches](alloc.csv) of 16,384 requests each.

| Request | Inline original | Inline either trial | Suspended original | Suspended direct | Suspended reuse |
|---|---:|---:|---:|---:|---:|
| Empty | 229.875 | 229.875 | 568 | 584 | 568 |
| Fixed 3 B | 309.875 | 157.875 | 648 | 512 | 496 |
| Fixed 4 KiB | 4,397.875 | 157.875 | 4,736 | 512 | 496 |
| Fixed 3 B split | 309.875 | 309.875 | 648 | 664 | 648 |
| Chunked 3 B | 389.875 | 389.875 | 728 | 744 | 728 |
| Retainable 3 B | 397.875 | 397.875 | 736 | 752 | 736 |

[Suspended.cs](Suspended.cs) delays one combined write for every request
until there is a registered continuation and the connection task is
incomplete. Check the held bytes before releasing it. Verify thread identity,
callback count, resumes, framing, alternating bodies and retained values.
A reusable IValueTaskSource keeps the driver off the allocation path.
After 2,048 warmup requests per mode, alternate the two modes across four
blocks of 4,096 calls and record the sum. Rotate all six build orders.

The 16 B difference on suspension disappeared. There is a separate cost
in generated code. In the [FullOpts listings](codegen.csv) Session.MoveNext
grew from 10,618 to 11,134 bytes for direct and to 11,274 for reuse.
DispatchAsync.MoveNext went from 9,590 to 9,620 bytes for both. Method
size depends on the consumer and JIT context. Compare within this build.

## Does the allocation saving reach the socket?

Each timing uses a fresh server for each build, case and order. Start with
1,024 warm requests. Then use 32 connections per sample in the first pass
and 96 in the repeat, each carrying 64 checked responses. Exercise all six
orders of the current server, a second run of that binary and the trial.
The two controls bracket timing variability. Each row records process CPU,
warm and final RSS, final private dirty memory, client p50 and p99, and
a signature with Date checked separately. The client includes connection
setup on the first request and EOF on the last.

In [socket](socket.csv) and [repeat](repeat.csv), after means direct. In
[reuse](reuse.csv), [reuse-repeat](reuse-repeat.csv) and the
[retained control](retained.csv), after means reuse. Report the median
of within-round changes relative to the average of the two controls.
The gap is the median absolute difference between controls divided by
their average. Tiering was off. Other compiler work shared the machine.

| Reuse, longer pass | CPU change | CPU control gap | Trials below both controls | Final RSS change | p99 change |
|---|---:|---:|---:|---:|---:|
| Fixed 3 B | −0.2% | 8.5% | 1/6 | +1.8% | −3.1% |
| Fixed 4 KiB | −7.3% | 19.6% | 3/6 | +1.0% | −37.3% |
| Split 3 B | −0.6% | 11.3% | 0/6 | +1.7% | +7.8% |
| Mixed | +8.0% | 7.2% | 0/6 | +1.1% | +29.3% |

The mixed workload runs two client threads over GET, repeated fields,
a selected single value, both fixed sizes, split, chunked with trailers
and a retainable echo. Each connection uses one case. Split sends the
head, checks the 100 Continue response and only then sends the body.
This forces fallback and includes the extra round trip. A single send
cannot guarantee a single server read. The deterministic probe separately
forces a split after one body byte.

Mixed CPU changed from −8.3% to +8.0% for reuse and from −11.2% to
+1.1% for direct. On the longer pass reuse lost to at least one control
in every mixed round. The p99 control gap was 23.3% on mixed and 72.1%
on 4 KiB. Final RSS on 4 KiB moved from −2.3% to +1.0% for reuse.
Final RSS measures a snapshot of the process. It cannot tell us which
specific objects survived or what the peak was.

The separate [socket allocation pass](meter.csv) brackets 4,096 dispatch
intervals per sample with precise process-wide GC counters after 1,024
warm exchanges. Each boundary is on the first request of a connection.
Two runs reverse build order. This includes listener and runtime activity.
These builds were excluded from timing.

| Allocated B per exchange | Original | Direct | Reuse |
|---|---:|---:|---:|
| Small GET | 199.38 | 200.65 | 199.74 |
| Fixed 3 B | 478.56 | 327.45 | 328.08 |
| Fixed 4 KiB | 4,568.95 | 327.37 | 326.78 |
| Split 3 B | 738.36 | 725.67 | 725.99 |
| Chunked 3 B | 914.24 | 910.99 | 912.50 |
| Retainable 3 B | 455.39 | 457.38 | 455.77 |

The savings on complete bodies survive socket I/O. Most writes here may
complete inline. The controlled delay is what exposed the cost of the
extra parameter. The socket counter cannot isolate that detail.

Retainable requests warranted a separate follow-up. The short reuse run
showed +70.8% p99 against a 16.6% control gap. The longer isolated check
showed −18.4% with a 65.6% gap. Both showed higher final RSS for reuse,
+1.6% and +1.3%. This does not establish a reproducible latency regression.

**Decision.** Reject the separate argument with a second memory slot.
Keep the shared slot as an allocation candidate only. The larger Session,
higher longer-run RSS and mixed CPU reversal make the case for shipping
inconclusive. Retest on a quiet host with generation and working-set
samples at equivalent collection boundaries. Preserve the held-write,
authority and suspension checks when evaluating any async compiler change.

## Checks

* [Hold](../Hold.cs) includes a separate 8,140 B write held over cancellation.
  The write must reference the precise input slice in both trials. It must
  use independent storage on the original. No premature budget refund or
  successor dispatch is allowed.
* [Authority](Authority.cs) extends the absolute-form example from
  [EndpointChecks](../../../../tests/library/csharp/EndpointChecks.cs)
  to a fixed borrowed POST. A second request changes the authority. All
  three builds passed with one-byte reads, a split body and a whole window.
* [check.sh](check.sh) also runs endpoint/field, budget, body and write
  lifetime, request and response deadline, and async response checks on each
  build. These passed. Full production verification, including the caller
  and EOF proofs, remains a separate requirement before shipping.

## Reproduce

Run from the root on the recorded public baseline with this folder added.
The inputs were unchanged through b5cb23d. SDK 11.0.101, runtime 11.0.1,
Linux x64, Xeon Platinum 8573C, server GC, two logical .NET processors.
Use available cores for taskset. Build first, then use tools/netns.py
for the socket commands where available. This host denied namespace
creation. Ports 19738 and 19739 were reserved for these runs.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
d=bench/representations/ownership/dispatch
m=bench.representations.ownership.dispatch
for mode in socket suspended meter; do python -B -m "$m.build" "$out" "$mode"; done
bash "$d/check.sh" "$out"
taskset -c 4 python -B -m "$m.collect" "$out" >"$out/alloc.csv"
taskset -c 4 python -B -m "$m.codegen" "$out" >"$out/codegen.csv"
taskset -c 3,4 python -B -m "$m.run" "$out" --server-cpu 2 --rounds 32 >"$out/socket.csv"
taskset -c 3,4 python -B -m "$m.run" "$out" --server-cpu 2 --rounds 96 --repeat >"$out/repeat.csv"
taskset -c 3,4 python -B -m "$m.run" "$out" --server-cpu 2 --rounds 32 --reuse >"$out/reuse.csv"
taskset -c 3,4 python -B -m "$m.run" "$out" --server-cpu 2 --rounds 96 --repeat --reuse >"$out/reuse-repeat.csv"
taskset -c 3,4 python -B -m "$m.meter" "$out" >"$out/meter.csv"
taskset -c 3,4 python -B -m "$m.run" "$out" --server-cpu 2 --rounds 96 --retained --reuse >"$out/retained.csv"
python -B -m "$m.report" "$out"
python -B -m unittest "$m.test_report"
```
