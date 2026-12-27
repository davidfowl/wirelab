# Keep a cursor only for an unfinished head

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Earlier layouts](../layout/)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message layout and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Keep [the local connection policy](../../../../spec/CONNECTIONS.md),
one head deadline and the announced final response at the request
limit. Preserve exact bytes and saved positions for suspended heads.
No second copy at handoff, no repeated backward search through a
previous prefix. Leave the connection place alone. Preserve the
stock slot size and avoid writing the cursor on ordinary completions.
Keep the same probe limit, ordinary throughput and p99 criteria.

## Remove work from the prompt path

[Earlier layouts](../layout/) saved an offset after the last line
feed. A separate offset enlarged every slot. Packing the offset
into the connection's place required extracting that place to
return or wake the connection. Throughput gains reversed when
client and server ran on separate CPUs.

Even the [stock listener](../../../../src/blood/idle.blood#L22-L49)
returns on a complete head before it needs to locate the current
line. A prompt request already skips that search. The new
[disposable build](build.py) changes the handoff instead.

* Leave the connection's 64-bit place and all poll operations
  untouched. Split the 64-bit request count in the parked connection
  into two 32-bit fields, the count and the saved offset.
* Keep full-width arithmetic in a worker. On return update the
  count, but save the offset only when parked with bytes and no
  pending upload or output. A quiet connection can still carry an
  old offset. The next head starts at zero when the worker has
  judged no prefix, including a pipelined successor.
* Keep the same [rounded transfer](../) as the previous candidates.
  There is still a field load on entry and a condition on return.
  The change removes a source-level store on the prompt path.
  We do not count machine instructions or assume a compiler removed
  the corresponding store.

The [nginx parser](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L1108-L1113)
keeps its position while waiting. The earlier [source review](../../../../tests/server/partial_heads/cursor/)
used [header buffer tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L112-L137)
to select pipeline and maximum-field cases. We kept the cases.
The count layout is specific to Blood. No upstream test run here.

## Does the state survive?

The [trace](events.jsonl.gz) reads back the saved field after
assignment. Before the next write the client checks every parked
prefix byte. Across 1,094 suspensions with new input, all events
agreed with the §638 packed build. The stock slot stayed at 376
bytes. The candidate made 33 backward LF comparisons and copied
115 bytes explicitly at handoff, compared with 560,711 comparisons
and 614,517 bytes on stock. Peak parked capacity was still 16,384
bytes vs 8,233 stock. This is visible capacity. Growth allocations,
parser visits and wakes without new input are outside those counts.
Keep the single-pass goal open.

The [quota check](quota.jsonl) sent 98 GETs on one connection
then paused an echo request at a field. A single write finished
that body and started the final request. All three listeners
returned distinct bodies in order, announced closure only on
response 100 and reached EOF. The traced listener showed offset
59, then zero on the new head's first byte, then 59. Pauses on
plain listeners use a short sleep. Only the traced run establishes
the exact suspension points. The check observes handoffs without
identifying the worker.

Both [ordinary examples](guards.log) also handled all 130 pipeline
splits. A fresh reply among 160 unfinished heads took 50 ms stock
and 79 ms here, measured from the first slow connection. Worst
probe time with 32 trickling clients was 29 and 55 ms. The
16-connection deadline check took 11.0 and 11.1 seconds. These
are individual observations.

## Assurance and limits

[Lean](Remember.lean) checks the save condition and proves
restoration or reset given the judged-prefix rule. The arithmetic
assumes the count is at most 100 and the cursor lies in a request
line of at most 8,194 bytes including CRLF plus 65,536 bytes of
fields. These are explicit assumptions drawn from the
[profile](../../../../src/blood/limits.blood) and
[listener validation](../../../../src/blood/listener.blood#L106).
The proof does not derive those premises from the parser, or
prove the compiled server satisfies them.

The [native bridge](bridge.py) checks the generated call sites
and compiles the three exact helpers separately in release mode.
They matched 20 Lean save decisions, seven count and six offset
samples. Also saving on pending uploads changed five answers.
Truncating counts to six bits lost four, and limiting offsets
to 16 bits lost two. These altered helpers ran outside the server.
The [replay tests](test_lazy.py) substitute the earlier real traces
for forgetting the cursor, copying again and growing the slot.
Their checked replies still passed. Their recorded work fails
this check.

Reuse the earlier [handoff, cursor and watch evidence](../packed/#how-closely-does-the-evidence-match-the-code)
for unchanged byte operations and scheduling. The watch model
does not reason about field widths or timing. The experiment
changes no shipping code and runs no sustained or release suite.

## What did ordinary clients pay?

The [shared](shared.jsonl.gz) schedule permits both processes
on CPUs 0 and 1. [Apart](apart.jsonl.gz) pins the client to 0
and the listener to 1. There are eight balanced rounds per
workload and placement, with two launches per design in each.
The original arm names `cursor` and `cursorRepeat` refer to the
new build. Pooled medians combine 16 launches per design. Paired
changes compare both launches' mean per round and take the
median of the eight percentage changes.

The fragmented workload sends 66 pieces to 160 peers, with a
verified probe after each piece and a distinct echo plus a GET
per peer. CPU per reply divides the server process clock by all
386 replies. Ordinary GET runs warm up with 20,000 requests then
measure 40,000. The [client](../../../../bench/scale/main.go)
replaces closed connections including at the end of the run.
With four connections, between 0 and 396 requests can carry
across either endpoint. If only the quota closes connections,
initial count plus 40,000 equals 100 times redials plus final
count. Lean bounds redials at 397 to 403 inclusive. The added
check rejects 396 and 404. This necessary condition alone can
miss an early close. It complements the direct quota test.

The first apart ordinary round coincided with heavy CPU
contention. Compilers and model checks shared the client CPU
for part of it. The first stock and candidate launches took
30.95 and 68.55 s including startup and warmup. Their measured
GET windows were 13.40 and 43.46 s. Server process CPU for
those windows was 4.18 and 8.28 s. Keep both samples. These
clocks cannot assign the rest of the delay to the client.
Contention can move both the pooled and paired medians. Treat
the changes as observations on this host, not controlled effects.

| Measure | Shared, stock → candidate | Apart, stock → candidate | Paired change, shared / apart |
|---|---:|---:|---:|
| Fragmented CPU, µs/reply | 694 → 743 | 789 → 664 | +2.95% / −18.35% |
| PSS after fragmented replies, KiB | 4,100 → 2,744.5 | 4,378 → 2,826.5 | −31.59% / −35.08% |
| Ordinary CPU, µs/GET | 18.49 → 19.61 | 17.60 → 14.94 | +3.59% / +3.97% |
| Ordinary GET/s | 30,303 → 23,833 | 37,079 → 46,095 | −11.48% / −1.05% |
| Ordinary p99, µs | 1,392 → 1,830 | 1,077 → 759 | −8.16% / +11.60% |
| Ordinary PSS, KiB | 2,122.5 → 2,119 | 2,118 → 2,119.5 | −0.12% / +0.09% |

All 4,224 probes met the strict one-second target. Worst probe
times went from 179 to 71 ms shared and 285 to 365 ms apart.
Worst client time to send a piece to all peers went from 91
to 95 ms shared and 77 to 194 ms apart. Maximum client wake
overrun beyond the intended 5 ms went from 20 to 98 ms shared
and 23 to 61 ms apart. Those are separate maxima, and probes
include scheduling on both sides. Ordinary trials logged 398 to
402 redials across 40,000 measured GETs.

**Keep the current listener.** Both candidate launches finished
with lower proportional memory after fragmented replies than
both stock launches in all 16 rounds. They beat both stock GET
rates in only one shared and two separate rounds. Pooling and
pairing disagree even on the direction for apart throughput
and both p99 comparisons. This test changes the buffer policy
and cursor together. It cannot attribute differences to a
particular store. Repeat the ordinary path with stock and both
small-slot cursors together on a quiet host before adoption.

## Repeat

Linux x64, Blood 0.0.19 (5e13f0cd), Python 3.12.14, Lean 4.19.0.
The experiment at 86f5cf77 uses the same Blood files as the
§638 source pin 9f587a2d. The builder verifies that equality.
The plain candidate passed six tests. Both candidate builds
passed check and lint with unused-effect advice. We reused the
ordinary stock and Go 1.27.5 client binaries by matching their
full §638 digests.

Reviewer `root` independently verified the helper results and
obtained a byte-identical four-case trace with the same executable
at e4cb1d2c. An initial temporary directory nested under a Git
checkout caused `git apply` to skip the cursor changes. Keep
`TMPDIR` outside Git. The builder now rejects that setup before
applying the patch. A first proof attempt used a reserved Lean
identifier and failed parsing. Renaming the parameter fixed it.

```sh
source env.sh
export TMPDIR=$(mktemp -d /tmp/lazy-head.XXXXXXXX)
m=bench.blood.resume.lazy
python -B -m "$m.bridge"
python -B -m unittest "$m.test_lazy" bench.blood.resume.packed.test_packed
python -B -m "$m.replay"
```

Use a full history for the source checks and builds. Reserve
port 18097 in an isolated host or namespace. This host denied
namespace creation, so loopback runs used an exclusive timing lock.
The following creates new data. Replay above checks the bundled
trace and executable digests. The fresh timing report verifies
binary consistency across trials and guards.

```sh
out="$TMPDIR/results"
python -B -m "$m.build" "$out" --trace
python -B -m "$m.build" "$out"
python -B -m bench.blood.resume.packed.build "$out" --only copy
python -B -m tests.server.partial_heads.client "$out/load"
taskset -c 0,1 python -B -m "$m.run" observe "$out" > "$out/events.jsonl"
taskset -c 0,1 python -B -m "$m.run" quota "$out" > "$out/quota.jsonl"
taskset -c 0,1 python -B -m "$m.run" guards "$out" > "$out/guards.log"
for mode in shared apart; do
    taskset -c 0,1 python -B -m "$m.run" "$mode" "$out" > "$out/$mode.jsonl"
done
python -B -m "$m.run" report "$out"
```
