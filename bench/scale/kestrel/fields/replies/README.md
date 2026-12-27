# Should a borrowed handler reuse fixed replies?

## Decision before measurement

The [earlier borrowed endpoint](../) creates a fresh HttpResponse
around one of six private bodies on every GET. Compare it with a
disposable handler that constructs six responses once and publishes
them only for reading. No new server API or cross-request input cache.
The server must still generate Date and decide connection lifetime
and framing per write under RFC 9110 §6.6.1 and RFC 9112 §§6.3, 9.3.
Preserve case-insensitive initial names, exact field values and line
order under RFC 9110 §§5.1, 5.3, 5.5. Check all six choices, including
missing and repeated fields, and a deliberately wrong lookup.

Use the same binary and four-client driver for both modes. Compare
short GETs, 50-field GETs and the 50-field case with 64 KiB replies.
The short path never selects the field. Vary the chosen body on the
wide requests. Keep duplicate processes for each mode in five shuffled
rounds. The slower cached copy has to beat the faster fresh one by at
least 10% server CPU and by more than the fresh spread in all five
rounds for that shape. Keep allocation, memory, client cost and tail
separate. A single-host measurement cannot set a release budget.

## Decision

Reuse a private set of fixed responses for an allocation saving if
the handler can guarantee read-only use and gets enough requests.
Keep the library unchanged. No shape met the five-round CPU rule.
A direct lookup saved 72 B per GET in isolation. On sockets both
cached copies allocated less than both fresh controls in 14 of 15
rounds. The exception is important. In wide round two one cached
copy allocated about 425 B/GET against 396 B/GET on its fresh pair.

[Raw measurements](trials.jsonl) cover 60 fresh server processes,
61,440 warmup and 245,760 measured GETs. Short and wide replies are
three bytes. Large means 64 KiB with the same 50-field request as
wide. Each table entry is a median of ten process summaries. CPU
and allocation are per GET. The driver reports sender CPU separately
and the delay until the last of four senders starts. Observed latency
includes both peers. The first GET includes connection setup.

| Shape | Response | Server µs | B/GET | GET/s | p50 ms | p99 ms | Client µs | Start ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Short | Fresh | 53.70 | 323 | 9,737 | 0.081 | 4.42 | 61.48 | 3.71 |
| Short | Cached | 62.59 | 256 | 10,001 | 0.077 | 4.01 | 67.90 | 3.86 |
| Wide | Fresh | 62.33 | 399 | 6,385 | 0.095 | 7.05 | 69.63 | 19.57 |
| Wide | Cached | 62.65 | 325 | 10,400 | 0.091 | 4.13 | 67.18 | 11.02 |
| Large | Fresh | 67.05 | 398 | 8,490 | 0.199 | 3.89 | 71.36 | 9.98 |
| Large | Cached | 69.26 | 330 | 8,259 | 0.207 | 3.69 | 90.69 | 9.47 |

Pair the same launch suffix within each round to measure differences.
The CPU column below reports the median of ten ratios. The gate
checks both copies against the faster fresh control in each round.
These statistics differ from dividing medians above.

| Shape | Paired B saved, min / median / max | Paired CPU | CPU wins | Both cached copies allocated less |
|---|---:|---:|---:|---:|
| Short | 1.92 / 61.125 / 140.83 | +20.84% | 1/5 | 5/5 |
| Wide | −28.86 / 74.13 / 140.94 | −15.87% | 0/5 | 4/5 |
| Large | 44.45 / 70.65 / 188.98 | +11.16% | 1/5 | 5/5 |

For wide round three two fresh copies used 24.93 and 126.31 µs/GET.
Both ran the same binary. Background builds shared this four-CPU
quota host, and measured batches took 0.115–5.134 seconds. Treat
the throughput and p99 values as observations under this schedule.
This does not resolve the default CPU target against nginx in #295.

| Shape | Response | First p99 ms | Reused p99 ms | PSS before / after MiB | Peak RSS MiB |
|---|---|---:|---:|---:|---:|
| Short | Fresh | 16.59 | 4.17 | 44.87 / 46.33 | 49.86 |
| Short | Cached | 9.29 | 3.83 | 44.87 / 45.85 | 49.38 |
| Wide | Fresh | 10.04 | 6.80 | 45.06 / 46.64 | 50.30 |
| Wide | Cached | 15.71 | 4.04 | 45.08 / 46.59 | 50.39 |
| Large | Fresh | 8.33 | 3.80 | 45.65 / 48.30 | 51.64 |
| Large | Cached | 7.32 | 3.60 | 45.63 / 47.69 | 50.94 |

Each [window](../../dated/run.py) measures 64 new connections after 16
warmups. First p99 is the slowest of 64 first replies. PSS is sampled
after warmup and after the measured batch. Peak is the larger of Linux
VmHWM and sampled RSS. Neither metric isolates managed retention.
Process CPU covers user and kernel work on all server threads.
The client numbers include wire verification. Only the application
mode changes between fresh and cached in each pair.

[Separation.lean](Separation.lean) proves the CPU predicate implies the
margin against each control for both copies. The [report](report.py)
replays it on all 15 sets of raw CPU nanoseconds. That comparison
requires equal request counts. Replay checks the schedule, duplicate
process samples, counters, timing ranks and binary continuity. Consistent
replacement of every recorded binary hash can still pass.

## The change and where it applies

The [host builder](build.py) starts from the [field selector](../Program.cs.in)
and the library at c49d9c92. It builds one executable with three modes.
All modes precompute the same six byte arrays. For each request the
borrowed handler reads the selected fields synchronously and derives
a code. The `borrow` mode constructs a new 200 response around the
selected bytes. The `cache` mode indexes six responses constructed
once before listening. The `alias` control uses the wrong reply for
the reverse pair. No cache holds a request, connection or borrowed span.

[Endpoint.FixedText](../../../../../src/csharp/Endpoints.cs#L68-L76)
already prepares one private response per route. Here we can extend
that pattern to several known choices on one route. The handler
does not mutate any entry. Applications can still change a
[response's lists](../../../../../src/csharp/Messages.cs#L50-L59)
and the arrays underlying read-only memory. A handler doing so after
submission would violate this experiment's ownership assumption.
Do not share responses carrying per-request values or producers.

### How much does one response cost?

[Isolating the initializer and lookup](objects.py) from the built
host against the exact socket-trial Http11.dll gave the
[following counts](objects.csv) at both sizes. The probe checks
response status, backing storage and identity after the window. All
body arrays and the destination reference list are outside the count.

| GETs | Fresh objects, B | Six private replies, B including setup |
|---:|---:|---:|
| 1 | 72 | 552 |
| 6 | 432 | 552 |
| 7 | 504 | 552 |
| 8 | 576 | 552 |
| 64 | 4,608 | 552 |
| 4,096 | 294,912 | 552 |

Fresh construction allocated 72 B per call. Lookup allocated zero.
The first cache construction in the process allocated 632 B. Further
constructions allocated 552. With this isolated accounting the table
needs nine requests on first use or eight later to allocate fewer
bytes overall. Keeping six replies reachable costs memory even for a
handler called once. The probe reports allocation on one managed thread.
It does not measure the reachable graph or network processing. Each
mode already holds 18 bytes or 384 KiB of payload, plus array overhead.

## How we checked the result

All three modes serve GET /stored-body. Each wide connection rotates
through missing, value, two, both orders and Value. Host and the
final Connection line count toward 50. The large body differs in its
first three bytes and contains the same remaining bytes for every
selection. Each socket gets 64 replies. The [client](../../../../library.py)
checks status, Date within the send/receive bracket with a one-second
allowance before send, exact length, every body byte, expected close
and final EOF. These checks would miss a stale but still plausible
Date and some field-list changes that leave the code unchanged.

This distinction matters for reuse. Pinned [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L1291-L1295)
obtains a Date value while building the headers. Its
[heartbeat test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L34-L62)
shows why that value may stay the same between writes. Here the
[writer](../../../../../src/csharp/ResponseBuffer.cs#L91-L101) still
formats Date per reply. A complete serialized head would also bake in
a connection decision. Only the application reply is reused. This is a
source comparison. We did not time Kestrel.

[Fields.lean](../Fields.lean) proves that selecting in wire order
agrees with filtering before folding. It assumes tokenization, matching
and whitespace trimming. The client tested all 80 combinations in that
proof's finite driver at both sizes. The ordinary and cached bodies
agreed. The [altered vector](controls.txt) differed at precisely four
positions per size. One more control with the same error count and
a different wrong byte fails the vector comparison.

[TLC](model.py) explored [324 distinct states](tlc.txt) in
[Replies.tla](Replies.tla) for two callers, six choices and one
write each. Pick is selection after field processing. Write observes
the retained value when sending. The invariant holds for read-only
publication. The wrong index fails after one pick. A shared mutable
slot fails after both picks and one write. Only the index fault ran
in C#. Weak fairness applies to the combined step. The model assumes
publication before use, distinct byte sequences and atomic observations.
It does not model the CLR, partial writes or the transport.

## Reproduction

Use Linux x64 and .NET SDK 11.0.101 with runtime 11.0.1, server GC
and tiering off. The timed host was built at d4f829d5. Codex root
independently rebuilt it and matched all six control vectors byte for
byte. Both builds generated identical Program.cs. Assembly hashes
differed. The reviewer compared metadata-order method names, signatures
and bodies through PEReader for 15 host methods and 903 library methods.
Those matched. MVIDs and CodeView PDB paths differed. The method
check compares IL body bytes from the RVA through GetMethodBody.Size.
It does not cover every metadata field, runtime code generation or
binary equality. At 30851dca the reviewer also matched all 28 isolated
allocation rows. Only the first build supplied timings.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.scale.kestrel.fields.replies
out=$(mktemp -d)
python -B -m "$m.build" "$out/app"
python -B -m "$m.objects" "$out/app"
python -B -m "$m.model"
python tools/netns.py taskset -c 2,3 python -B -m "$m.run" "$out/app" controls > "$out/controls.txt"
for i in 1 2 3 4 5; do
    python tools/netns.py taskset -c 2,3 python -B -m "$m.run" "$out/app" full --round "$i" >> "$out/trials.jsonl"
done
python -B -m "$m.report" "$out"
python -B -m "$m.report"
python -B -m unittest "$m.test_replies"
```

This host denied network namespace creation. Runs used exclusive
loopback port 18125 and released the shared timing lock after each round.
