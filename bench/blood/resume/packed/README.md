# Can a cursor fit the shipping slot?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Previous experiment](../)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered responses. The cost bounds below are local policy.
Keep the exact incomplete head, its deadline and the connection's
original place through each handoff. Start each pipelined head with
a fresh cursor. Recover both the place and the last line start from
one existing 64-bit word. Test the saved offset against an independent
prefix search and require the previous combined design's work counts,
with the stock slot size. The scanner must never search a prior read
backwards and there must be no second explicit copy at suspension.

Keep the previous prompt, split, trickle and deadline guards on the
ordinary example. Do not adopt a smaller slot at the expense of a
missed probe, a slower ordinary path or a worse tail. This is a
disposable experiment against 9f587a2d.

## Keep the slot small

Even clients that send a complete request in one write pay for a
larger table. Both [prior cursors](../../../../tests/server/partial_heads/cursor/)
added eight bytes per connection on this compiler. The previous
combined design also rounded the saved buffer to a power of two so
the next worker could take it without another explicit copy.

The [build](build.py) applies that same change to a private checkout.
The connection already stores its place in a 64-bit word. Use the
low 16 bits for the place and the upper 48 for the line start. The
[connection cap](../../../../src/blood/limits.blood) is 16,384. A
worker keeps a normal integer offset for the duration of a visit.
Only the worker holding the connection updates the saved word.
The poller, address accounting and table indexing still take the
original place. Renaming the field makes an old direct read fail
at compile time. On the ordinary path this trades extra arithmetic
for a smaller table relative to the previous experiment.

The [nginx parser](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L871-L903)
[keeps its position](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L1108-L1113).
The previous [source comparison](../../../../tests/server/partial_heads/cursor/)
used its [buffer tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L112-L137)
to choose pipeline and long-field cases. We retain those cases.
Packing the offset is specific to Blood. No upstream test or
comparative production server run here.

## Which work disappeared?

Each [trace](events.jsonl.gz) covers 1,094 suspensions with new
input across four schedules. There is a long field arriving a
letter at a time, several short lines split by byte, a maximum
field with aligned cuts and two heads that share a write. The
[driver](../../../../tests/server/partial_heads/cursor/observe.py)
waits for the listener's exact saved bytes before the next write,
checks ordered replies and follows each case with a GET.

| Build | Slot bytes | Backward LF comparisons | Bytes copied at handoff | Peak saved capacity, bytes |
|---|---:|---:|---:|---:|
| Stock | 376 | 560,711 | 614,517 | 8,233 |
| Separate cursor | 384 | 33 | 115 | 16,384 |
| Packed | 376 | 33 | 115 | 16,384 |
| Packed, forget cursor | 376 | 69 | 115 | 16,384 |
| Packed, copy each time | 376 | 33 | 614,517 | 8,233 |

The packed trace agreed with the separate cursor at every cut
except for layout. This saves 4 KiB across 512 slots compared
with the separate cursor. A full block still grows before a
would-block read. At the largest observed prefix the capacity
difference vs stock would cost about 4 MiB across 512 such
connections. These numbers count logical capacity. They exclude
allocator size classes, transient growth and pages actually in use.

Both altered builds returned the expected replies. Substituting
their observations into the packed trace fails the work checks.
The driver compares restored offsets to a full prefix search.
It ignores empty wakes. Reply checks cannot tell identical GET
replies apart. A scan count covers the backwards line search only.
Whole-head checks, forward parsing and internal copies during
growth still cost work. Keep the single-pass parser goal open.

## How closely does the evidence match the code?

[Position.lean](Position.lean) proves an unsigned word is enough
when the place fits 16 bits and the offset fits 48. It proves that
replacing the saved start preserves the original place. The proof
uses natural arithmetic and bounds the intermediate result. It
assumes valid places and offsets. The profile limits a field line
to 8,192 bytes and a field section to 65,536, far below that
offset bound. The proof does not derive bounds from the parser.

[The bridge](position.py) verifies the exact helper text in the
generated listener, then compiles those helpers separately in
native release mode. Lean and Blood agreed on 36 combinations,
including the largest word. Truncating the decoded place to eight
bits changed 18 results. Truncating the offset to 16 changed 12.
The faulty decoders never ran in listeners. These are sampled
compiler checks. They cannot prove that each live caller passes
the right word. Trace events observe restored line positions,
not poller tokens.

The previous [cursor proof](../../../../tests/server/partial_heads/cursor/Cursor.lean)
assumes valid cuts and that extensions skip no LF. The
[handoff proof](../../../../tests/server/partial_heads/Handoff.lean)
assumes successful storage, modeled growth and capacity, and
arithmetic in range. Neither proof verifies the compiled listener.

The unchanged [watch model](../../../../tla/Watch.tla) still passed
TLC in 58,704 states with one worker available and 60,036 with
both potentially stuck. Losing an event, clearing late arrivals
and joining silently broke the invariant. Watching first, failing
to join and waiting for a worker broke liveness. Two connections,
two workers and two sends per connection are modeled. Weak fairness
covers guarding and offering, strong fairness covers noticing,
seeing or joining, working and taking up the watch. TLC models
scheduling with abstract places. It cannot check packed offsets,
real elapsed time or storage.

An independent rebuild by `root` at ecae3d28 matched both packed
binary hashes. Its trace driver at bf3c8cd1 produced four identical
rows, including the binary identifiers. The packed-only ordinary
guards passed separately (53 ms to the fresh reply from the first
slow connection, 130 splits, 8 ms worst trickle probe, 11.1 s
deadline). Its native and Lean check at bf97a30e agreed on all
36 results and both fault counts. Its f46c78e5 archive passed all
11 replay tests, both reports and the direct trace comparison. Fresh trace replay checks the
shape and consistency of binary identifiers. A consistently
substituted identifier can still pass. The bundled replay also
checks the exact trace hashes.

## What did ordinary clients pay?

Both [ordinary builds](guards.log) served a fresh client alongside
160 unfinished heads (44 and 51 ms from opening the first connection),
handled 130 pipeline splits and closed the 16 slow heads within
11.1 and 11.0 s. The worst additional probe alongside 32 trickling
clients took 251 and 19 ms. These are individual runs.

The [shared](shared.jsonl.gz) and [apart](apart.jsonl.gz) trials
keep the previous eight rounds of two launches per design in
balanced order. Each placement has 64 fresh processes across two
workloads. In the raw rows, `copy` and `repeat` are stock.
`cursor` and `cursorRepeat` both run the packed binary.
With shared affinity both parties can run on CPUs 0 and 1. With
separate affinity the client has CPU 0 and the server CPU 1.

The fragmented client sends 66 pieces to 160 peers with a prompt
GET after each piece. The server process clock covers those replies
and 160 distinct echoes with their pipelined GETs. PSS is sampled
in KiB. Ordinary runs warm up with 20,000 GETs before measuring
40,000. Pooled medians below combine 16 launches per design in
each cell. Paired changes compare the means of both launches in
each round, then take the median of the eight changes.

| Measure | Shared, stock → packed | Apart, stock → packed | Paired change, shared / apart |
|---|---:|---:|---:|
| Fragmented CPU, µs/reply | 746 → 628 | 676 → 467 | −16.7% / −11.7% |
| PSS after last fragment, KiB | 4,351 → 3,662 | 4,581 → 3,661 | −16.5% / −20.2% |
| PSS after replies, KiB | 3,973 → 2,779 | 4,292 → 2,967 | −30.0% / −31.8% |
| Ordinary CPU, µs/GET | 14.68 → 16.11 | 12.14 → 14.69 | +1.4% / +1.5% |
| Ordinary GET/s | 42,702 → 39,791 | 54,639 → 39,151 | −7.98% / −2.62% |
| Ordinary p99, µs | 969 → 961 | 460 → 826 | +14.25% / +13.92% |
| Ordinary end PSS, KiB | 2,112 → 2,112 | 2,123 → 2,123 | 0.0% / −0.2% |

All 4,224 probes met the strict one-second deadline. Worst observed
probe time rose from 48 to 78 ms shared and 113 to 269 ms apart.
Worst client time sending one piece to all peers was 93 vs 36 ms
shared and 36 vs 39 ms apart. Maximum client wake overrun after
the planned 5 ms pause was 98 vs 35 ms shared and 70 vs 29 ms
apart. These are separate maxima. A probe includes scheduling on
both sides. Do not subtract the client times from server CPU.

**Keep the shipping server.** Both packed launches beat both
stock launches on final fragmented PSS in all eight rounds per
placement. They did that for fragmented CPU in only two rounds
per placement. For prompt throughput they did it in zero shared
rounds and one apart. Shared p99 moved in opposite directions
under pooling and pairing. Neither placement cleared the combined
ordinary-path criteria. Other jobs, including TLC and builds,
shared this host during the experiment. Time results need a quiet
repeat. The comparison changes both cursor handling and buffer
policy. It cannot isolate the cost of decoding the place. Next
compare the separate cursor directly with the packed cursor while
keeping transfer identical, and include a layout with two narrow
fields if the compiler can preserve the slot size.

## Reproduce

Linux x64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0, Python 3.12.14.
Use a full Git history for the listener and helper builds. Source
`env.sh` and provide TLC at `TLC_JAR`. The previous Go 1.27.5
client was reused by matching its full SHA-256 in the
[earlier timing archive](../shared.jsonl.gz). The command below
builds it afresh if needed. Do not expect identical hashes from
a different toolchain or client build path.

```sh
p=bench.blood.resume.packed
h=tests/server/partial_heads
lean -DwarningAsError=true "$h/Handoff.lean"
lean -DwarningAsError=true "$h/cursor/Cursor.lean"
python -B -m "$p.position"
python -B tla/check-watch.py
python -B -m unittest "$p.test_packed" bench.blood.resume.test_resume tests.server.partial_heads.test_handoff tests.server.partial_heads.cursor.test_cursor
python -B -m "$p.run" report
python -B -m "$p.run" timing
```

A first stock build tried to reuse another live checkout's
compiler database and failed with a workspace-root error. Each
build now gets its own database. The original packed trace build
completed and matched the independent private-database build.
The ordinary builds passed four stock and six candidate native
tests. Check and lint passed with `unused_needs` advice.

Use an isolated host or a network namespace for captures. This host
denied unshare. A shared lock serialized loopback runs on port
18097. Allow CPUs 0 and 1. The load samples are short diagnostic
runs. There is no sustained test, CI change or shipping source
change. The full release gate remains separate.

```sh
out=$(mktemp -d)
python -B -m "$p.build" "$out" --trace
python -B -m "$p.build" "$out"
python -B -m tests.server.partial_heads.client "$out/load"
taskset -c 0,1 python -B -m "$p.run" observe "$out" > "$out/events.jsonl"
python -B -m "$p.run" report "$out"
taskset -c 0,1 python -B -m "$p.run" guards "$out" > "$out/guards.log"
for mode in shared apart; do
    taskset -c 0,1 python -B -m "$p.run" "$mode" "$out" > "$out/$mode.jsonl"
done
python -B -m "$p.run" timing "$out"
```
