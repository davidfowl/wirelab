# How much can one worker keep after a burst?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Last-refund comparator](../size_class/)

## Expectation before measurement

Preserve RFC 9112 §§6.3 and 9.3 body boundaries and successors,
the charged budget through each reply, the quiet 10% growth rule,
both existing peak allowances, and the two-second GET deadline.
Keep all rotating, held and tiny schedules. Do not promote on a
miss. No forced settlement, warm-up or extra cleanup step.

When new bytes actually overflow 8 KiB, a known fixed body can skip
all intermediate heap classes and ask for the charged size. An
unknown chunked body can use at most five intermediate capacities,
each at most twice the confirmed prefix. Ask for 4 MiB only on actual
overflow beyond 258,048 bytes for that chunked limit. Never resize
past existing capacity on a speculative direct read in this range.
Keep the same last-refund action to isolate the collector.

## Why separate fixed and chunked bodies?

The pinned Rattle [allocator bins](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L24-L63)
change at 8 KiB. An upload that moves between workers can cause
multiple owners to allocate intermediate blocks. A known length
permits [skipping](compact.patch) those intermediate allocations. A
chunked request with a 4 MiB charge could end before even a second
byte. Always jumping to the full limit would also violate the
[existing small input check](../size_class/capacity.py). Instead,
choose the first fitting stage among 16,384, 32,768, 65,536, 131,072
and 258,048 bytes before entering the large class. The last value is
the [small block boundary](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20).
Use the original growable vector for larger configured limits above
4 MiB. The ready handler still owns the final vector.

[Compact.lean](Compact.lean) proves the resulting class on a fixed
body above 8 KiB and a chunked one with the default 4 MiB limit.
The class through 258,048 bytes stays below twice the confirmed
length once that length exceeds 8 KiB. The initial capacity is zero.
A successful append never exceeds the charge. The read path may
offer only spare capacity to the direct read. A blocked buffered
read calls no acceptance closure. Assume exact byte capacity from
successful reserve_exact and no other growth. The pinned allocator
can map larger regions and keep pages after drop. This proof cannot
bound process RSS. A slow fixed upload that reaches 8,193 bytes can
retain slots for all 4 MiB on this path.

## Native bounds and measured costs

Use the [same native build recipe](../size_class/#reproduce-on-linux-x86-64)
through the refund build. For an additional compact adapter apply
[compact.patch](compact.patch) to the refund tree before building
and comparing its publication with its verdict. The comparator is
exactly [the earlier refund binary](../size_class/refund/sha256),
including the eligibility check for release after a 4 MiB transfer.
Both include timestamps and a capacity probe. Neither adds a barrier,
a background timer or a new cleanup call.

The source under src/rattle and the plan audit are identical on
561e1983 and 4ad15359. This run reused the audited 561e1983 action
graph and cached unchanged dependency outputs described in the earlier
experiment. The new collector reran the native http11 library and
soak adapter actions through verdict and publication with Rattle
3237c149. Both [comparison binaries](sha256) matched their own
verdicts. This is a development build. The compiler, cached artifacts
and extraction are trusted.

The [original check](standard.csv) passed all 20 cases against the
ordinary diagnostic. The [expanded comparison](sizes.csv) includes
48 capacities per build, each paired with a separate checksum and
both credit successors. The probe initially attempted 192 requests
on a single connection and saw EOF while expecting a capacity reply.
The [configured limit](../../../../../src/rattle/src/phase.rs) is
100. Each framing now uses its own connection for 96 requests.

At 131,073 and 258,048 chunked bytes, the refund collector reported
4,194,304 slots. Compact reported 258,048. At **258,049 bytes**
both still held 4,194,304. The changed rule moves this discontinuity
later. It leaves a cost for medium bodies. Both [parked completion
orders](credit.jsonl) passed at one and four workers.

The [partial probes](partial.csv) use a one-worker server for
each framing. At every prefix the client waits for its TCP output
queue to drain, probes the free budget from another connection,
waits 10 ms, probes again and records process RSS and virtual
size. After checking the complete checksum, a successor on the
upload socket must observe the full budget. All 118 samples kept
the expected credit. The table gives changes for a single extra
byte in each 4 MiB message, in KiB.

|Body|Byte sent|Refund RSS change|Compact RSS change|Refund VM change|Compact VM change|
|---|---:|---:|---:|---:|---:|
|Fixed|8,193|0|20|0|4,608|
|One chunk|258,049|0|264|0|4,608|
|Chunks up to 4 KiB|258,049|0|256|0|4,608|

These are process snapshots. The client cannot prove how many
bytes the server consumed at a stop, which worker owned a block
or whether the observed pages were reused. [Controls](test_compact.py)
reject an early refund, a missing observation at byte 8,193 and
three substitutions of the prior collector. Replacing every candidate
RSS sample with 1,000 KiB still passes the ledger check. Live socket
probes establish checksums. CSV replay does not recheck payloads.

Reviewer Codex `root` independently reran Compact.lean at 6f077dc0
and checked the direct path against the spare-capacity condition.
The [last refund](../room/eight/refund/model/) and [parked upload](../room/eight/refund/parked/model/)
TLC models still apply to the unchanged reservation protocol. Neither
models heap behavior.

## Reproduce with the pinned environment

The comparison assumes a fresh output root under a location accepted
by the native build. Set `ordinary`, `refund` and `compact` to
absolute executable paths with matching .verdict artifacts as
described above. Run each command independently. The first script
uses "fit" as its legacy CSV column name for any candidate. In this
directory that column identifies the compact build by digest. Host
policy denied network namespaces, so the recorded finite tests ran
on separate loopback ports on CPUs 2–4. Use the isolated launcher
where available.

```sh
source env.sh
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
lean -DwarningAsError=true "$d/compact/Compact.lean"
python tools/netns.py python -B -m "$m.size_class.capacity" --capture "$ordinary" "$compact" >"$out/standard.csv"
python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$compact" >"$out/credit.jsonl"
python tools/netns.py python -B -m "$m.compact.check" "$out/observed" --probe "$refund" "$compact"
python tools/netns.py python -B -m "$m.room.measure" "$refund" "$out/observed/turnover" --bounded "$compact" --eight
python tools/netns.py python -B -m "$m.compact.check" "$out/observed/held" --held "$refund" "$compact"
```

For replay use the checked-in archive and pins. A live comparison
exits 1 on a miss. Replaying a failed comparison validates the
preserved records and prints its misses.

```sh
python -B -m "$m.compact.check"
python -B -m unittest "$m.compact.test_compact" "$m.size_class.test_fit"
python -B -m "$m.room.replay" "$d/compact/turnover" --sha256 "$(head -1 "$d/compact/sha256")" --bounded "$(tail -1 "$d/compact/sha256")" --eight --lean
```

## What survived turnover?

**Keep the patch experimental.** The [20 launches](turnover/)
counted 6,480 checked responses with zero errors. Four one-byte
controls passed. Neither build exceeded startup plus 64 MiB. Both
missed startup plus 36 MiB and cold growth on at least one full
upload. The driver exited 1.

Each row gives medians of four starts, including both rotating and
persistent sockets. Server CPU spans process lifetime per checked
response. Client CPU and runnable wait measure the driver thread
during active windows. GET p99 is the highest period p99, which is
the maximum among 60 steady requests in that period.

|Body|Build|10% misses|Peak misses|Final quiet KiB|Peak KiB|Server µs/reply|GET p99 ms|Driver CPU / wait ms|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|Fixed|Refund|1|2|5,278|38,074|5,645|36.82|444 / 282|
|Fixed|Compact|0|0|1,682|34,478|6,969|48.26|683 / 263|
|Chunked|Refund|0|0|3,750|32,416|5,986|22.49|721 / 369|
|Chunked|Compact|2|1|6,422|35,746|6,201|18.23|707 / 320|

Compact fixed bodies passed all four starts but cost more CPU and
worse median tail latency. The rotating compact chunked case grew
from 5,948 to 6,888 KiB. A persistent one grew from 5,896 to
6,936 KiB and reached 39,884 KiB against 38,064 KiB. These are
process measurements after turnover. They do not establish that
any particular size of block or any vector survived on a worker.
The 4 MiB charge was refunded and all 32 MiB were available again.

A possible next comparison is a capped shared cache for the prefix
alone. The [previous pool](../pool/) changed the API to borrow entire
requests. [Its zero-slot control](../turnover/) did not establish
a peak benefit from reuse alone. A prefix would have to stay with
each paused connection and return before dispatch, with a separately
accounted copy into the owned body. A new test would need a matching
zero-slot build, a nonblocking fallback, and evidence for both the
idle cache and simultaneous copies. No prefix cache ran here.

## What did the held schedule miss?

The [16 starts](held/) all passed, including 2,880 GETs observed
under six held uploads in 5,184 successful responses. The median
final quiet RSS across four fixed trials fell from 29,850 to
26,304 KiB. Across four chunked trials it rose from 28,304 to
30,412 KiB. Compact cut server CPU per checked response in five
of eight pairs and worst-period GET p99 in six, unlike the fixed
turnover result. The processes shared a host with other work.

Each cell uses the median of four starts. Scheduling is measured
before the client write. Dispatch spans client entry to server
dispatch, including transport. Send measures server dispatch to
start of output. The client clock and server clock are monotonic
on the same machine.

|Body|Build|Server µs/reply|GET p99 ms|Scheduling µs|Dispatch µs|Send µs|
|---|---|---:|---:|---:|---:|---:|
|Fixed|Refund|5,774|12.795|608|799|1.33|
|Fixed|Compact|4,060|9.455|504|461|1.33|
|Chunked|Refund|6,016|14.400|327|635|1.32|
|Chunked|Compact|4,165|6.345|376|168|1.37|

The held schedule keeps credit in use until a one-byte upload
finishes. The [last-refund guard](../size_class/#what-did-the-last-refund-buy)
cannot trigger for that final upload. Keep the turnover failures,
the intermediate-size cost, the separate mixed workload and overnight
qualification requirements visible. No shipping change.
