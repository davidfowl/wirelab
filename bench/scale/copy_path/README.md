# Does the 64 KiB CPU gap depend on sendfile?

**The gap remained with file copying enabled.** In five short rounds at
[51223297](https://github.com/davidfowl/wirelab/commit/51223297),
nginx with sendfile off used clearly more CPU than both sendfile-on
controls in four rounds. It used clearly less CPU than both C# controls
in three. Both comparisons held in the same round twice. None of the
other decisions cleared the noise checks. Keep the standard comparison
and the [C# CPU issue](https://github.com/davidfowl/wirelab/issues/295)
open. Disabling sendfile alone did not bring the servers level here.

### First process window

Each column gives a median of five processes. CPU and client runnable
wait are in µs per checked GET. p99 is client latency in µs. The last
three columns are server PSS in KiB. Each row appears in every
launch position once.

| [Current reader](reader/trials.jsonl) | Server CPU | Client CPU | Client wait | p99 | GET/s | Start | Sampled peak | End |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx on | 21.83 | 34.55 | 34.89 | 762 | 28,571 | 2,857 | 2,866 | 2,866 |
| nginx on repeat | 25.97 | 34.04 | 39.97 | 1,410 | 17,842 | 2,830 | 2,830 | 2,830 |
| nginx off | 39.00 | 39.31 | 37.99 | 1,461 | 17,124 | 2,866 | 2,866 | 2,866 |
| C# | 110.20 | 50.40 | 115.85 | 3,214 | 8,999 | 39,038 | 44,902 | 44,902 |
| C# repeat | 128.46 | 59.37 | 164.29 | 4,964 | 6,839 | 38,544 | 44,466 | 44,466 |

Even the same nginx binary produced markedly different throughput.
The reader, client, other builds and tests shared one host. Treat
these as paired comparisons of the initial window. They cannot
establish warmed deployment performance.

In the [first series](trials.jsonl) the nginx medians were 26.54 and
26.90 with sendfile and 41.41 without. C# used 119.91 and 117.05.
Turning sendfile off clearly raised CPU in four rounds and still cost
less than C# in four. Across the two series all 1,000,000 measured
responses and 250,000 warmup responses passed the byte checks.

## Expectation before measurement

[Scale](../) reported a C# CPU gap at 64 KiB in both the short and
long warmups. Keep the [existing nginx baseline](../run.py) for
[#294](https://github.com/davidfowl/wirelab/issues/294) and
[#295](https://github.com/davidfowl/wirelab/issues/295). In a separate
comparison, turn off only nginx's sendfile directive. If avoiding a
copy accounts for most of the gap, disabling sendfile should raise
nginx CPU and put it near the C# controls. Otherwise the difference
requires another explanation. A configuration change can also alter
batching, buffering and system calls. It cannot isolate a copy by itself.

Use the original short case in five rotated rounds. Each process
serves four connections, 5,000 warmup GETs and 20,000 measured GETs.
Repeat both the default C# and single-process sendfile-on nginx
binaries in each round. Call a difference clear only when the two
controls agree on direction and both gaps exceed the spread between
controls. Each gap must also reach 10% of the larger CPU value in its
pair. Keep the [long warmup](../csharp-watch.csv) separate.

Keep RFC 9112 §6.3 framing and the original byte checks. The PUT
must create the stored value. Every subsequent GET must report 200,
a length of 65,536, no transfer coding and the original octets.
Record client and server CPU separately, including runnable wait,
and count replacement connections. Check actual system call counts
on short, separately instrumented launches. Do not time those as
performance trials.


## Why repeat the measurement?

The first run used e90ba8b0, server sources at 4ad15359. While it was
under review, [#296](https://github.com/davidfowl/wirelab/issues/296)
changed the shipping reader. We repeated the five rounds at 51223297
with the same client, nginx, settings, host affinity and tests.
The [new probes](reader/trace.jsonl) also matched the three call paths.
The later series does not isolate
the cost of changing the reader since host contention can change.

## How the samples were taken

The [builder](build.py) adds a final handshake after printing all results
from the [existing driver](../main.go). This holds the sockets open for
the last process samples. Each request timer starts after dequeue and
stops after byte verification, before replacing a closed connection.
Wall time includes redials and excludes sorting. Process CPU includes
the client sorting and reporting interval. Report server and client
CPU in microseconds per measured reply. PSS is read after warmup,
approximately every 25 ms while waiting, and at completion. The highest
sample is a lower bound on peak memory.

In [run.py](run.py) the C# store has 28 slots and the runtime config
enables server GC. The processes inherit CPUs 0 and 1 for timed runs.
No processor-count override was set. We changed only the sendfile
directive between nginx configurations. Its DAV store serves a file
from a temporary directory. The C# handler serves an array from a
dictionary. The stock limits also differ. A new socket replaces a
retired one at up to 100 requests for C# and 1,000 for nginx.
[Replacement.lean](Replacement.lean) bounds the replacement counts if
only those limits cause closures. Up to four partially used connections
enter and leave the measured interval. Thus 197–203 redials are possible
for C# and 17–23 for nginx. A wrong count inside the range can still pass.

The thread clocks only count tasks with the same ID, birth tick and name
in both scans. Runnable wait sums time ready without a processor and can
exceed wall time across threads. Keep the signed difference between
process CPU and covered thread CPU. In the first comparison two C# threads
disappeared during every trial, leaving 34.6–99.1 µs/GET outside the
thread breakdown. The process clock still counts their work. Seeing two
HTTP watch threads cannot identify which thread served any given GET.

The [separate call counts](trace.jsonl) show 200 successful sendfile and
200 writev calls in nginx with sendfile enabled. Turning it off produced
400 pread64 and 400 writev calls. C# made 200 sendmsg calls. Reviewer
Codex shutdown_review rebuilt .NET independently at e90ba8b0 and
[repeated the three probes](review.jsonl) with the same Go and nginx
binaries. The counts above agreed. The .NET assembly hashes differed,
as did some other calls. These probes count calls without payload lengths.
They cannot establish which route every byte took during timed runs.

## Reproduce

Use a fresh working tree of the stated revision with the project
submodules at their pinned commits. Build C# at 4ad15359 and 51223297
for the two captures. Copy each store's entire Release output into
`comparison/boundary/csharp/bin/Release/net11.0` in a separate clean
checkout containing the capture harness, or build the harness at
e90ba8b0 and again after merging 51223297. For each capture start
with a fresh job directory. Replay both archives at the revision
containing this report.

```sh
source env.sh
unset DOTNET_PROCESSOR_COUNT
j=$(mktemp -d)
u=bench.scale.copy_path
dotnet build comparison/boundary/csharp -c Release --disable-build-servers
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$j/nginx"
python -B -m "$u.build" "$j/driver"
run=(python tools/netns.py taskset -c 0,1 python -B -u -m "$u.run" "$j/driver/client" "$j/nginx/objs/nginx")
"${run[@]}" --trace > "$j/trace.jsonl"
"${run[@]}" > "$j/trials.jsonl"
```

The host denied namespaces. We reserved loopback ports 18124 and
18125 and ran without the launcher. The initial untimed probes ran
without taskset. Capture used Linux x86-64, .NET SDK 11.0.101,
runtime 11.0.1, Go 1.27.5 and nginx 1.31.12
[at the project revision](../../../comparison/boundary/build-nginx.sh).
Build outputs remained outside the pinned nginx checkout.

```sh
python -B -m bench.scale.copy_path.report
python -B -m unittest bench.scale.copy_path.test_report
out=$(mktemp -d)
cp bench/scale/{main.go,copy_path/driver_test.go} "$out"
(cd "$out" && go test -count=3 main.go driver_test.go)
```

The driver tests alter only the last byte or the length and require
the intended failure. Replay rejects a changed binary, a wrong
directive, missing server work and timed records with tracing enabled.
Stable digest substitutions across all records could pass. The
replacement proof needs only the four live sockets, their initial
and final request counts and one closure per exhausted quota. No
new listener concurrency policy is proposed here.
