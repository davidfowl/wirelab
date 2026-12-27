# Does a short reply need to touch the pending writer?

**Keep the current .NET 11 writer.** The [experiment](candidate.patch)
skips two memory field assignments when a single nonblocking send finishes
immediately. At 100 open connections it cost more CPU in all four pairs.
The only clear win came on the two-buffer control, which bypasses the
new send. [#295](https://github.com/davidfowl/wirelab/issues/295) stays open.

## What changes for an application?

Nothing in the API. A small response can already combine the head and body
in one buffer. The existing asynchronous writer records that memory before
trying the socket, even if the socket accepts it all. The candidate tries
the span first. It returns a completed ValueTask on success, keeps only
the unsent suffix on a short send, and keeps the whole buffer if the first
send would block. Both paths use the same write registration. They
copy the same bytes. [Large replies](../reply64/) still use two segments.

Kestrel's [sender](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketSender.cs#L20-L92)
also separates a single segment from a list. Its
[slow reader test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/ResponseTests.cs#L851-L913)
informed the [earlier comparison](../stack_pair/). Here we fill the socket
*before* the first write as well. We read those references and ran the
WireLab controls. We did not run Kestrel.

## What did the client see?

Medians of four launches per row from [48 processes](trials.jsonl).
Four [Go senders](../../scale/main.go) share the host with one server
at a time. Only four requests can be in flight, even at 1,000 open
connections. CPU is process µs per GET, p99 is exchange latency in µs,
and memory is sampled peak server PSS in MiB.

| Body | Open | Server | Server CPU | Client CPU | GET/s | p99 | MiB |
|---|---:|---|---:|---:|---:|---:|---:|
| 3 B | 4 | Stock | 30.79 | 17.83 | 29,270 | 786 | 42.82 |
| 3 B | 4 | Candidate | 30.82 | 18.07 | 29,088 | 794 | 42.98 |
| 3 B | 4 | nginx | 13.86 | 17.45 | 50,763 | 295 | 2.80 |
| 64 KiB | 4 | Stock | 73.71 | 37.71 | 13,381 | 1,925 | 42.80 |
| 64 KiB | 4 | Candidate | 60.63 | 35.46 | 15,320 | 1,686 | 42.59 |
| 64 KiB | 4 | nginx | 18.01 | 28.19 | 36,359 | 360 | 2.81 |
| 3 B | 100 | Stock | 30.75 | 20.17 | 27,727 | 1,021 | 43.85 |
| 3 B | 100 | Candidate | 36.51 | 21.65 | 24,898 | 981 | 44.06 |
| 3 B | 100 | nginx | 13.65 | 18.00 | 48,868 | 299 | 2.84 |
| 3 B | 1,000 | Stock | 36.46 | 23.18 | 24,189 | 1,286 | 51.73 |
| 3 B | 1,000 | Candidate | 31.26 | 21.87 | 27,448 | 671 | 50.40 |
| 3 B | 1,000 | nginx | 14.19 | 20.42 | 46,312 | 290 | 3.29 |

Each workload ran twice in stock, candidate, nginx order. We repeated with
both the workloads and the server order reversed. The candidate stayed
in the middle. Each process served 20,000 warmup and 40,000 measured GETs
(5,000 and 20,000 for 64 KiB). All 780,000 warmups and 1,680,000 timed
responses passed the client's status, length, framing and byte checks.

For each order, the slower candidate must use at least 10% less CPU
than the faster reference and win by more than the reference spread.
It passed **1/8 against stock and 0/8 against nginx**. At 1,000 open,
the first candidate pair cost 38.19 and 26.08 µs against 35.95 and 48.15.
The reversed pair cost 34.67 and 27.85 against 36.98 and 35.81.
The better median hides both misses. [Lean](../../scale/kestrel/fields/replies/Separation.lean)
agreed with all 16 [decisions](report.py).

The [nginx comparison](../../scale/copy_path/) uses one process and
sendfile. C# accepts 100 requests per connection and nginx accepts
1,000. For 3 B on four connections this means about 400 versus 40
redials in the measured window. Neither redialed at 1,000 open. CPU and
throughput include reconnects and client bookkeeping. Exchange p99
excludes reconnects. The report separates each process's CPU from
summed runnable wait on Linux threads present at both samples. Wait
can overlap and short-lived threads can be missed. This closed loop
cannot predict production latency. Measure reader and dispatch costs
with and without redials before changing the writer again.

## What stayed alive?

Both writers held 144 managed bytes plus a 56-byte array after the first
gather send on x64. [BenchmarkDotNet](bdn.jsonl) reported **0 B/op**
for both warmed writers. Each [operation](Bench.cs.in) includes immediate
WriteAsync completion, a synchronous peer read and a byte comparison.
These times include both ends. They exclude setup, queuing and HTTP.

| Bytes | Stock | Candidate | Candidate | Stock |
|---|---:|---:|---:|---:|
| 83 | 3,498.6 | 3,141.3 | 3,257.6 | 3,251.7 |
| 4,096 | 3,641.8 | 3,382.2 | 3,663.5 | 3,680.9 |

Columns are launch order. Values are median raw ns/op from five measured
iterations of 16,384 operations after three warmups, in process with
MemoryDiagnoser and no outlier removal.

## Which mistakes would we catch?

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
sets message length and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. If the socket accepts bytes 1 and 2 of
`[1,2,3]`, retrying from byte 2 sends `[1,2,2,3]`. [Scalar.lean](Scalar.lean)
proves by induction that accepted bytes followed by the remaining bytes
equal the original and accepted length equals the sum of counts. It
assumes a stable buffer and accurate bounded prefix counts over a finite
trace, with zero for would-block. It proves neither progress nor delivery.
No proof connects the compiled C# or scheduler to those assumptions.

The [checks](Check.cs.in) exercise nonzero offsets, a 6 MiB suspended
write, cancellation, reference release and EOF. A prefilled socket must
keep a whole pending tag, then cancel or deliver it and the next write
in order. We added this prefill control and seeded data after timing
and reran against the timed libraries. The [controls](controls.txt)
also cover two-buffer sends, response suffixes, pipelining, links,
replacement and lengths. Stock, candidate and a version limiting the
first send to 13 bytes passed. Advancing one byte too little on that
split build failed with exit 42, as predicted by Lean's counterexample.

Reviewer `admission_gap_reviewer` rebuilt 7fed2790 and reproduced the
controls, mutation, proof, eight report tests and archived decisions.
The fresh DLL hashes differed. This reproduced behavior only. Timings
were not repeated independently.

## Replay and repeat

From the repository root with Lean 4.19.0, replay the committed files.

```sh
source env.sh
m=bench.csharp.scalar_write
lean -DwarningAsError=true bench/csharp/scalar_write/Scalar.lean
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
```

For new data use Linux x64, .NET SDK 11.0.101, runtime 11.0.1,
Release with server GC and runtime async, Go 1.27.5 and BenchmarkDotNet
0.16.0-preview.2. Fetch [the pinned nginx source](../../../comparison/README.md#production-server-sources)
and keep [the stock revision](https://github.com/davidfowl/wirelab/commit/5889ebf398f05d94a352f2fd0702be18a76c24c4)
available to Git. Reserve the CPUs and loopback ports. This host denied
network namespaces. We used the repository's port locks, ephemeral
control sockets and an exclusive timing lock.

```sh
set -eo pipefail
d=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=4 UseSharedCompilation=false
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$d/nginx"
nginx="$d/nginx/objs/nginx"
python -B -m "$m.build" "$d/build"
python -B -m bench.scale.copy_path.build "$d/driver"
python -B -m "$m.control" "$d/build" > "$d/controls.txt"
export DOTNET_PROCESSOR_COUNT=2
taskset -c 0,1 python -B -m "$m.run" "$d/build" "$d/driver/client" "$nginx" > "$d/trials.jsonl"
taskset -c 0,1 python -B -m "$m.bdn" "$d/build" > "$d/bdn.jsonl"
python -B -m "$m.report" "$d"
```

The first attempt used the standard scale driver. It closed its pipe
before the final sample and produced zero rows (BrokenPipeError).
Use the [handshake build](../../scale/copy_path/build.py) above. The
runner checks the driver hash before timing. Replay requires the
archived Go and nginx binary hashes and runtime configuration. A different
toolchain can fail that check. Within a run, the same Store loads each
tested library. Hashes associate controls, timings and microbenchmarks
within that run. They cannot detect consistent relabeling of every file.
