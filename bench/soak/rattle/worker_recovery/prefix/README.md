# Can two shared prefixes avoid worker-local growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous compact trial](../compact/) · [Borrowed full bodies](../pool/)

## Decision before measurement

Keep the application API that owns each request. Preserve RFC 9112
§§6.3, 7.1 and 9.3 body framing and successor checks, admission before
Continue, one grant through all pauses and output, the 10% quiet
growth check, both peak allowances, each GET deadline and client
progress. Compare exactly the same prefix allocation strategy with
zero or two idle slots. Keep fixed and tiny cases as controls.
Any miss leaves the change experimental.

Only a chunked upload charged 4 MiB can use a staging vector.
Wait for actual bytes past 8 KiB. Try to pop one empty vector from
the shared budget, with a single nonblocking lock attempt. On any
miss allocate outside the lock. Park the vector with its connection.
Copy a completed medium body to an exact owned vector or promote
to the final charge on actual overflow of the 258,048-byte stage.
Only then clear and try to return the prefix before dispatch. A
contended or full cache discards the vector. No worker waits for
another worker to finish a body. Allocation and copies still cost
time. Compare hit counts, conditional storage bounds and actual
resident memory separately.

## Which transfers own each allocation?

In the [disposable collector](cache.patch), `compact_upload` takes
one prefix when actual chunked payload first exceeds 8,192 bytes.
The [pinned lock](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/sync/mutex/at_once.rt#L15-L24)
is tried once. A miss goes straight to allocation, even if another
worker owns a full cache. The vector moves with the paused upload
through [the existing worker handoff](../../../../../src/rattle/src/room.rs).
Neither a direct read that fits nor an empty read can acquire another
prefix. `detach` copies into the final vector outside the lock,
then clears the old vector. The lock protects only the idle list.
A nonblocking lock attempt does not bound time for allocation, drop,
a copy or the unchanged [last refund](../size_class/refund.patch).

For successful requests, `collect_into` detaches once at medium
completion if it did not detach on earlier promotion. A completed
258,048-byte request owns a distinct vector, even though its capacity
equals the prefix capacity. The end of collection prevents a second
return. A failed or abandoned upload can drop its prefix without
offering it back. Counts only balance for the successful schedules
tested here. No shared prefix reaches the handler.

[Prefix.lean](Prefix.lean) assumes a validated charge, a monotonically
growing payload and exact requested vector capacities. The collector
recognizes the stage by capacity, so rounding could break the argument.
A buffered append sees at most 8 KiB. A direct append in this range
must fit, so neither path skips the prefix. `accumulate` proves the
counts across one append. `complete` accounts for the return on
medium completion. Replaying the actual lengths uses those same
counts, including a prefix returned **before** its final terminator.
The list lemma assumes faithful copying. The proof does not verify
the compiler, the vector operations, socket handling or ownership
transfer in the worker implementation.

With a 32 MiB body budget the eight active 4 MiB grants and two idle
slots permit **2,580,480 additional payload bytes** at peak, including
overlap with owned copies. Two idle prefixes alone can retain 516,096
bytes. The previous compact patch asked for 16,384 slots at 8,193
chunked bytes. Both new builds can hold 258,048 there while parked.
The unchanged fixed path can hold all 4 MiB at that point. The bound
covers prefix capacity only. It excludes metadata, allocator retention,
other temporaries and RSS.

The [TLC model](model/Prefix.tla) checks three finite jobs with
two grants, zero or two idle slots, one optional park per job and
nondeterministic cache miss or discard. It explores 296 and 1,050
states respectively. [Six faults](model/check.py) expose early
return, another take on resume, credit returned on resume, excess
idle storage, a false save and waiting instead of falling back.
The first five violate invariants. The last can leave a job stuck.
Weak fairness of aggregate progress assumes an enabled step eventually
runs, and all bodies can complete. No deadlines, scheduler fairness,
byte copies, allocator behavior, cancellation or per-thread atomics
are modeled. Codex `root` independently reproduced the initial Lean
and TLC checks at 0c6e5dc2, before the per-length projection was added.

## Does the native listener really reuse the prefixes?

[The socket test](capture.py) pauses three different chunked uploads
at 8,193 bytes each. A successful Continue precedes each body. Another
socket reads the counters and credit. Each wave finishes the bodies
in a different order. Distinct checksums and lengths test the copies
and clearing of reused prefixes. A successor on each finished socket
checks the budget after cleanup. The schedule runs twice per listener
at one and four workers on each build.

All [56 observations](prefix.csv) matched. In both two-slot processes
the first wave saved two prefixes and discarded one. The second wave
reused two of the three needed. No hits occurred with zero slots.
In the reverse order, the upload with 258,049 payload bytes gave
back its stage with no free credit and no terminating chunk yet.
After its reply the successor observed 4 MiB free. At the end of
each wave all 12 MiB were available again. Both [zero](zero-credit.jsonl)
and [two](two-credit.jsonl) also passed both completion orders of
the earlier fixed and chunked credit and refusal test.

The zero-slot and two-slot listeners agreed on [all 48 final
capacities](sizes.csv) and passed the original 20 cases against the
ordinary adapter ([zero](zero-standard.csv), [two](two-standard.csv)).
The 258,048 to 258,049 discontinuity remains. Every smaller completed
chunked payload above 8 KiB in the probe used its own exact length.

[Mutations](test_prefix.py) reject false takes, hits, saves, returns
and refunds. Changing both final capacities at 8,191 chunked bytes
from 8,192 to 8,191 passes, as both fit the small growth rule.
Neither final capacity implies an allocation history. Live payload
checks do not survive as body bytes in the archive. Snapshots read
separate relaxed counters and the idle length, so require controlled
stops. They cannot establish which worker owned the vector, prove
mutual exclusion or separate contention from empty or full misses.
The timed schedules below **do not query** these counters. They
cannot quantify cache hits during turnover.

## Turnover and held requests

The [20 turnover launches](turnover/) completed 6,480 responses with
zero errors. Start 12 with no idle storage and rotating chunked sockets
grew from 3,232 to 3,768 KiB (16.6%). This comparison exited 1.
All ten starts with two slots passed the growth test. Neither arm
exceeded the eight-worker allowance of startup plus 36 MiB or the
original startup plus 64 MiB. The tiny controls still charge the
full 4 MiB for one chunked byte.

These are medians of four starts per full body and two per tiny body.
Server CPU spans process lifetime per checked response. Driver CPU and
runnable wait cover the active windows. GET p99 is the worst period
p99, the maximum among 60 samples in that period.

|Body|Slots|Final quiet KiB|Peak KiB|Server µs/reply|GET p99 ms|Driver CPU / wait ms|
|---|---:|---:|---:|---:|---:|---:|
|Fixed|0|1,698|34,460|7,385|39.980|580 / 302|
|Fixed|2|1,694|34,488|7,677|66.015|970 / 392|
|Chunked|0|3,766|34,146|4,237|35.175|648 / 505|
|Chunked|2|2,232|30,882|5,545|26.560|614 / 434|
|Tiny|0|1,662|1,662|260|6.520|70 / 39|
|Tiny|2|1,648|1,648|308|6.955|97 / 32|

The cache is ineligible on fixed and tiny requests, which still
show large timing differences on this shared machine. The chunked
result pairs lower quiet memory with higher server CPU. A repeat
with the shipping path, the [mixed workload](../allocation/) and
independent timing remains necessary.

The [16 held launches](held/) passed. All 5,184 responses completed,
with 2,880 GETs under six unfinished uploads. Medians use four
starts. Scheduling measures time before the client write. Dispatch
covers client entry through server dispatch, including transport.
Send covers dispatch to start of output. The client and server use
the same host monotonic clock.

|Body|Slots|Final quiet KiB|Server µs/reply|GET p99 ms|Scheduling µs|Dispatch µs|Send µs|
|---|---:|---:|---:|---:|---:|---:|---:|
|Fixed|0|26,308|5,475|26.615|423|811|1.37|
|Fixed|2|26,314|5,152|41.680|400|980|1.30|
|Chunked|0|28,374|4,426|10.540|343|301|1.31|
|Chunked|2|26,838|4,556|11.330|310|894|1.30|

The two-slot build lowered quiet memory and peak in five of eight
held pairs. Server CPU and highest period p99 each worsened in four
of eight pairs. These are small samples on a shared host. Codex
`root` independently reran the probes at 1a57773d with these same
two binaries and reproduced both hashes, all 56 observations and
all 48 capacity comparisons byte for byte. The seven tests and
Lean projections at that revision also passed independently.

## Do those results hold at 64 workers?

[The next 18 launches](extra/) compared the ordinary owning collector,
the zero-slot strategy and two slots, then reversed the order. Every
arm includes the server clock instrumentation. Both prefix strategies
also change the collector and cleanup policy. Only zero versus two
isolates the idle cache. These finite tests retain the original
five-second mixed traffic window per period and prior quiet waits.
They do not run the overnight qualification.

Each build missed quiet growth once in two one-byte starts. All six
partial starts missed. These hold eight grants, pass a single byte
on each body and test independent progress before completing fixed
and chunked bodies. Final quiet KiB on the two-slot build went
from 4,068 to 5,016 and 4,008 to 4,620. The ordinary runs went from
30,368 to 45,052 and 33,352 to 51,816. Neither improved absolute
figures nor complete credit recovery remove these misses.

Both mixed starts with two slots passed peak and quiet. The two
zero-slot starts missed quiet, and both ordinary starts missed peak
and quiet. Each row reports a separate timed start. The number of
completed requests varies. Both two-slot starts ran in the middle,
so the measurements cannot isolate order effects.

|Collector|Checked|Peak / limit KiB|Quiet growth|Server µs/reply|GET p99 ms|Driver CPU / wait s|
|---|---:|---:|---:|---:|---:|---:|
|Ordinary|9,165|89,056 / 67,196|14.4%|1,612.0|146.61|4.58 / 5.11|
|Zero|9,842|56,912 / 67,212|12.6%|1,304.9|145.07|4.63 / 5.16|
|Two|14,002|43,496 / 67,212|−65.0%|1,032.7|129.69|5.35 / 4.23|
|Two|19,888|39,880 / 67,216|2.7%|798.6|63.05|5.23 / 4.63|
|Zero|11,443|51,708 / 67,212|10.4%|1,231.4|177.14|5.40 / 4.37|
|Ordinary|10,142|89,972 / 67,168|27.3%|1,462.5|154.02|5.61 / 4.26|

Across the 18 extra starts, 76,210 checked replies completed with
zero observed reply errors. The workload also recorded 732 refusals,
360 cuts and 6,938 resets, counted separately. Every quiet reading
showed all 32 MiB available. The driver exited 1. Keep the tiny and
partial misses, earlier [compact failures](../compact/) and [overnight
qualification](https://github.com/davidfowl/wirelab/issues/9) open.

## What prevents promotion?

The [previous compact bound](../compact/Compact.lean) kept chunked
capacity below twice the received length between 8,193 and 258,048
bytes. **This experiment loses that bound.** At 8,193 received bytes
the parked vector can ask for 31.5 times the payload. The later
handler sees 8,193 slots after a copy. This is a regression against
the earlier experimental target even though both strategies preserve
the [shared admission policy](../../../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit),
which limits reserved decoded bytes.

The shipping defaults are a private 128 MiB budget and a 16 MiB
request limit. Neither uses this cache. Only the explicit budget and
4 MiB test limit activate it here. Applying the collector and last
refund would also touch paths outside that combination. The refund
uses Rattle's `release_kept`, unavailable in the compatibility build.
It would need a separately verified toolchain boundary or removal.
Do not introduce cache routes, counters or constructors to the public
API from this diagnostic.

## Reproduce on Linux x86-64

Start with the [ordinary and refund recipe](../size_class/#reproduce-on-linux-x86-64)
at 561e1983. Native src/rattle sources and the plan checker are identical
through db32b682. For each new arm apply [compact.patch](../compact/compact.patch)
and [cache.patch](cache.patch) on the refund tree before the native
build. For two slots also apply [two.patch](two.patch). The latter
changes one adapter argument. Verify each executable matches its own
verdict and use absolute paths for `ordinary`, `zero` and `two`.

This run reused the audited graph and unchanged lower-level artifacts
from the ordinary recipe. Pinned native Rattle 3237c149 rebuilt http11
through Typing once and the two soak adapters separately through
Verdict and Publish. Both [binary hashes](sha256) match their respective
verdicts. The compiler, extraction and cached dependencies are trusted.
Both builds include diagnostic clocks and the extra probe routes.
The archived build predates incoming client changes in #328.

Run each capture independently. A live miss exits 1. The host did
not allow the namespace launcher, so the recorded runs used loopback
on CPUs 2–4 on a shared machine. Use isolation when available.

```bash
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=bench.soak.rattle.worker_recovery
p=bench/soak/rattle/worker_recovery/prefix
out=$(mktemp -d)
for arm in zero two; do
    python tools/netns.py python -B -m "$m.size_class.capacity" --capture "$ordinary" "${!arm}" > "$out/$arm-standard.csv"
    python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "${!arm}" > "$out/$arm-credit.jsonl"
done
python tools/netns.py python -B -m "$m.prefix.capture" "$out/observed" "$zero" "$two"
python tools/netns.py python -B -m "$m.room.measure" "$zero" "$out/observed/turnover" --bounded "$two" --eight
python tools/netns.py python -B -m "$m.prefix.capture" "$out/observed/held" "$zero" "$two" --held
python tools/netns.py python -B -m "$m.prefix.extra" --capture "$out/observed/extra" "$ordinary" "$zero" "$two"
```

Replay checks the archive and reports preserved misses. The turnover
driver calls zero slots `baseline` and two slots `bounded`. The
original capacity script calls each candidate `fit`.

```sh
lean -DwarningAsError=true "$p/Prefix.lean"
python -B -m "$m.prefix.model.check"
python -B -m "$m.prefix.replay"
python -B -m "$m.prefix.extra"
python -B -m unittest "$m.prefix.test_prefix" "$m.compact.test_compact" "$m.size_class.test_fit"
python -B -m "$m.room.replay" "$p/turnover" --sha256 "$(head -1 "$p/sha256")" --bounded "$(tail -1 "$p/sha256")" --eight --lean
```
