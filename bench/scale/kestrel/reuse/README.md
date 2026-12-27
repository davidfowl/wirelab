# What does one previous request save?

## Rule before measuring

Preserve the raw request target (RFC 9112 §3.2) and the exact trimmed
Host value (RFC 9110 §§5.5 and 7.2) delivered by the existing server.
The handler can keep both strings. A connection may reuse an immutable
string only when all bytes match, including case. Keep at most one
target and one Host through 64 bytes each, never pooled slices. Preserve
validation, projection, authority selection, deadlines and idle release.

The [pinned Kestrel review](../#3-parse-materialize-and-reuse) shows how
matching raw targets and known headers can avoid string decoding on
consecutive requests. It links the implementation and upstream tests.
Try the idea on disposable copies only. Compare repeated inputs with
alternating pairs, varying path and Host separately. Use a distinct
response for each combination. Keep both body sizes and repeat every
server in each of six rounds with the [matched driver](../dated/).
Keep the earlier 10% CPU rule and control spread in at least five
rounds per size for a speed claim. Measure allocation and retained
memory separately. A CPU reversal on changing traffic, a value mismatch
or unknown quiet cost rules out promotion.

## Decision

**Keep the current reader.** Reuse saved managed allocation in all 48
paired observations. Median savings were 98 to 102 bytes per repeated GET
and 46 to 47 when one value changed. Neither size cleared the CPU rule
in more than one of six rounds. The changing 3 B case even reversed
direction between duplicate pairs (+29.23% and −16.31% CPU).

[Trial records](trials.jsonl) cover 589,824 measured GETs after 147,456
warmups. Each row below is a median of 12 process summaries. CPU is
µs per GET, allocation is managed bytes per GET, p99 is milliseconds.
Client CPU includes validation. The server and four senders shared
CPUs 0 and 1 on a Linux host with other builds in progress.

| Body | Fields | Server | CPU | Allocation | GET/s | p99 | Client CPU |
|---|---|---|---:|---:|---:|---:|---:|
| 3 B | repeat | Stock | 55.10 | 554 | 12,170 | 3.56 | 64.77 |
| | | Reuse | 43.78 | 450 | 14,847 | 2.24 | 41.69 |
| | | Kestrel | 92.02 | 178 | 9,368 | 3.08 | 66.55 |
| 3 B | change | Stock | 50.46 | 550 | 13,039 | 3.43 | 61.87 |
| | | Reuse | 62.90 | 507 | 11,319 | 3.47 | 61.97 |
| | | Kestrel | 91.33 | 229 | 9,603 | 3.21 | 57.81 |
| 64 KiB | repeat | Stock | 63.21 | 549 | 12,532 | 1.52 | 67.75 |
| | | Reuse | 59.50 | 443 | 12,268 | 1.61 | 68.50 |
| | | Kestrel | 135.14 | 1,302 | 7,106 | 3.17 | 93.25 |
| 64 KiB | change | Stock | 73.16 | 549 | 10,521 | 2.68 | 81.35 |
| | | Reuse | 77.12 | 504 | 10,677 | 2.65 | 77.24 |
| | | Kestrel | 154.91 | 1,355 | 5,855 | 4.09 | 110.45 |

Both stock copies served more GETs/s than both terminal Kestrel copies
in 1/6 small and 6/6 large rounds on repeats. With changing inputs the
counts were 3/6 and 3/6. Stock used less CPU in 3/6 and 6/6 rounds on
repeats and 5/6 and 6/6 on changes. These are strict orderings with no
margin. The reuse decision uses a tighter condition. The slower copy
must use at least 10% less CPU than the faster stock copy and save more
than the spread between stock copies. Only repeat rounds 4 (small) and
1 (large) met it.

## What changed on the wire?

[One executable](Program.cs.in) selects four precomputed arrays by
checking the method, path and Host. These origin-form paths require no
normalization. Each array starts with a different byte. The short reply
omits the earlier Link and X-Label fields. The client still checks
status, Date, framing, all body bytes, connection reuse and final EOF.
These timings cannot isolate the cost of those fields or of parsing.

[The driver](run.py) cycles through pairs 0, 1, 3, 2, changing one
input on each step. The two paths differ only in case. The domains
end in .org or .net. This allows 32 target hits and 31 Host hits per
64-request connection. Distinct values on every request for both
fields would exercise a different cost. Repeated inputs alone passed
on both [wrong builds](build.py). Each reused an equal-length string
for one field. Varying just that field yielded the exact stale body
on 32 of 64 replies. The unaffected pattern still passed.

Each size uses two fresh launches of each build per round. Rotate
the six positions and reverse pattern order between rounds. Stock and
reuse share the same host files. Only Http11.dll changes. The [existing
driver](../dated/run.py) checks the loaded Kestrel Core 11.0.1 hash.
Server GC, tiering disabled and 64 requests per connection apply to
both servers. The [report](report.py) includes start delay for the
last client lane separately from process CPU and response latency.
Measured batches lasted 129 to 2,286 ms. Startup, scheduling and
duplicate variance prevent a steady-state or tail claim.

## What survived collection?

[Eight processes](quiet.jsonl) reserved 10,128 slots with a 60 s
head timeout. Each answered a request with a 64-byte path and 64-byte
Host on 10,000 sockets. After 250 ms and collection, all sockets
answered a different request and closed as requested. Positive
differences mean more memory with reuse. Each pair has one stock
and one candidate run, in alternating order.

| Candidate minus stock | Pair 1 | Pair 2 | Pair 3 | Pair 4 |
|---|---:|---:|---:|---:|
| Populated managed bytes | 170,072 | 160,296 | 161,424 | 171,320 |
| Managed growth from empty, bytes | 161,480 | 152,656 | 5,457,648 | 5,457,552 |
| PSS growth, KiB | 2,281 | −428 | −7,117 | 5,051 |
| RSS growth, KiB | 1,468 | −352 | −6,708 | 5,220 |

Two empty stock processes reported about 10 MB versus about 4.7 MB
for the others. The median paired increase is 16.57 bytes per
populated peer, or 280.95 bytes after subtracting the empty snapshots.
Keep both. Sampling begins without waiting for every accept slot
to arm. We cannot attribute the split to a specific cause. [GC.GetTotalMemory(true)](Program.cs.in)
estimates live managed bytes. Empty-to-full differences include
startup effects. Process memory samples come from separate procfs reads.
No stable PSS or RSS penalty follows.

Why only 16–17 additional managed bytes per connected peer in the
populated snapshots? A [separate handler](Weak.cs.in) retained only
weak references to these two strings. Forced collections found both
values alive on **128/128** quiet peers in [both copies of both
builds](weak.jsonl). After the second request replaced both values,
no old string survived. This is consistent with two additional
references per object. It does not identify the stock roots or prove
what happens with other handlers. The report displays new observations
even if survival changes. The unit test pins only the archived counts. Wire is also constructed by
[client code](../../../../src/csharp/ClientConnection.cs), which would
pay for the two extra fields without using the lookup.

## What did we verify?

[Lean](Previous.lean) proves exact delivery and the bound on the
next slot by induction step from a bounded prior slot. The model assumes
exact code-unit comparison, valid ASCII and owned decoding. There is
one sequential reader per connection. No state is shared across
connections or new concurrent protocol introduced.

[The check](check.py) calls the compiled helper by delegate and compares
returned text, retained state and reference identity against 240 samples
per field. The candidate matched all 480. Each altered helper disagreed
18 times for the changed field. The samples include case changes and
lengths 63, 64 and 65. They do not cover every input, trimming, projection,
the separate root shortcut or authority selection. The tests reject
missing launches, different builds across patterns and incomplete
resumption. A plausible changed allocation or live counter passes.
Neither the proof nor summaries certify the whole parser.

Reviewer shutdown_review rebuilt [54980c3e](https://github.com/davidfowl/wirelab/tree/54980c3e)
and repeated all 12 socket controls in a separate archive, then
checked Lean, both compiled helpers and the counts from
[5d40493c](https://github.com/davidfowl/wirelab/tree/5d40493c).
The reviewer independently calculated the paired savings and CPU
decisions. They also reproduced all four weak-reference observations
from [2f415864](https://github.com/davidfowl/wirelab/tree/2f415864)
and checked the archived quiet arithmetic. The performance trials
and 10,000-peer snapshots were run once.

## Repeat

Use the tools in [the matched comparison](../dated/#reproduce-on-linux-x86-64)
and the same Linux CPU assignments. Keep at least 16,384 descriptors
available per process for the quiet check. Use new output paths.
These manual checks do not add CI work.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.scale.kestrel.reuse
python -B -m unittest "$m.test_reuse" bench.scale.kestrel.dated.test_report
python -B -m "$m.report"
out=$(mktemp -d)
python -B -m "$m.build" "$out/apps"
python -B -m "$m.check" "$out/apps"
python -B -m "$m.weak" "$out/apps" build
mkdir -p ../scratch/wire
measure_reuse() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.$1" "$out/apps" "$2"
}
measure_reuse run controls
measure_reuse run smoke > "$out/smoke"
measure_reuse run full > "$out/trials.jsonl"
measure_reuse quiet smoke > "$out/short"
measure_reuse quiet full > "$out/quiet.jsonl"
measure_reuse weak run > "$out/weak.jsonl"
python -B -m "$m.report" "$out"
```

Network namespaces were unavailable here. We used exclusive port
locks on loopback and the same timing lock without the namespace wrapper.
