# Does packing the cursor slow ordinary requests?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Stock comparison](../packed/)

## Expected behavior

Keep the [§638](../../../../docs/JOURNAL.md#638--can-blood-save-its-place-without-a-larger-slot)
request shapes and deadlines. RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Test the cost of encoding the scan offset
alongside the connection place. Give both native examples the same
rounded buffer transfer policy and LF cursor. Require identical
work counts at all observed cuts and keep the strict one-second
probe deadline. The packed build should preserve ordinary GET/s
and p99 on both CPU placements. Keep the prior stock comparisons
open even if the layouts agree.

## What is held constant?

A quiet client keeps a slot even if it never sends a partial head.
The wide cursor adds eight bytes to the 376-byte slot. Packing it
into the upper 48 bits of the connection place saves 4 KiB over
512 slots but adds arithmetic. Both keep the same power-of-two
buffers, deadline and credit for time queued for a worker.

[The source check](source.py) compares every Blood file at
9cecc429 to the §638 pin 9f587a2d, then generates both examples.
Only `room.blood` and `shutdown.blood` differ. Applying just the
[position edit](../packed/build.py) to the wide example makes all
144 files identical. The earlier comparison used [nginx's saved
state](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L1108-L1113)
and [header buffer tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L112-L137)
to motivate retaining scan progress over a partial line. Reuse
that source review and the long-field and pipeline cases. No
upstream tests were run.

[The §638 traces](../packed/events.jsonl.gz) replayed with 33
backward LF comparisons and 115 explicit bytes copied at handoff
in 1,094 suspensions per layout. Both held up to 16,384 bytes.
Forgetting the cursor or repeating the copy still returned all
replies but failed the work checks. The trace excludes allocation
totals, internal growth copies and complete parser visits.
The [position proof](../packed/Position.lean) assumes representable
places and offsets. Reuse the [§638 evidence](../packed/#how-closely-does-the-evidence-match-the-code)
for the unchanged byte, scan and watch code. The watch model
cannot check field layout or elapsed time.

## An unexpectedly long first check

[The guards](guards.log) passed all 130 splits and the 16-connection
deadline on both. Worst probe with 32 trickling clients was 5 ms
wide and 15 ms packed, both under one second.

With 160 partial heads the guard reported **1,077 ms wide and
32 ms packed**. The total starts before opening any of the 160
slow connections. The fresh connection has a five-second dial
timeout. Its verified GET uses a two-second socket timeout.
The one-second probe guard is a different check.

[The follow-up](phase.py) wraps that same guard. It records each
connect and verified fresh GET and samples the server process
clock around the first total interval. Setup covers opening all
160 slow clients and sending their prefixes. GET covers sending
and reading and includes scheduling on both sides. The second
GET uses the same connection after the original pause. These
fresh processes cannot locate the earlier delay.

Across [six trials](first.jsonl.gz) and an independent
[reverse order](reverse.jsonl.gz) by `root` at 90db6ace with
the same two binaries, the first total ranged from 33.2 to
94.2 ms. Setup peaked at 73.0 ms, the fresh dial at 1.64 ms,
the first GET at 56.0 ms and the later GET at 104.5 ms. Server
CPU during the first interval peaked at 35.2 ms. These separate
maxima cannot be added. Preserve the earlier observation. It did
not recur and its cause remains unknown.

## Timed comparison

The [shared](shared.jsonl.gz) and [apart](apart.jsonl.gz) runs
keep the [existing driver](../../../../tests/server/partial_heads/cursor/timing.py).
Each of eight balanced rounds starts each design twice per
workload. Shared client and server both use CPUs 0 and 1. Apart
gives the client CPU 0 and the server CPU 1. In the inherited
report, `copy` and `repeat` are wide, `cursor` and `cursorRepeat`
are packed. No stock arm ran here.

The fragmented client sends 66 pieces to 160 peers with one
probe after each step. Each peer ends with a distinct echo
and a pipelined GET. Server CPU per reply divides process
time by all 386 replies. PSS is sampled in KiB. Ordinary
runs warm up with 20,000 GETs then measure 40,000. Pooling
takes the median of 16 launches per design. Pairing compares
both launches' mean in each round then takes the median of
the eight percentage changes.

| Measure | Shared, wide → packed | Apart, wide → packed | Paired change, shared / apart |
|---|---:|---:|---:|
| Fragmented CPU, µs/reply | 721 → 614 | 598 → 451 | −14.18% / −26.07% |
| PSS after fragmented replies, KiB | 2,734.5 → 2,850.5 | 2,799.5 → 2,698.5 | +3.41% / +1.34% |
| Ordinary CPU, µs/GET | 27.56 → 19.27 | 15.29 → 18.68 | −17.20% / +59.83% |
| Ordinary GET/s | 20,252 → 29,906 | 42,750 → 31,745 | +11.84% / −33.53% |
| Ordinary p99, µs | 2,508 → 1,621 | 872 → 1,204 | −13.63% / +71.61% |
| Ordinary PSS, KiB | 2,124.5 → 2,117 | 2,126 → 2,117 | −0.33% / −0.37% |

All 4,224 probes met the strict one-second target. Worst probe
times rose from 86 to 137 ms shared and fell from 204 to 169 ms
apart. Worst client send time for one piece across all peers was
93 vs 103 ms shared and 101 vs 42 ms apart. Maximum client wake
overrun beyond the requested 5 ms was 65 vs 45 ms shared and
24 vs 20 ms apart. Probe durations include both sides' scheduling.

**Keep the shipping listener.** Both packed launches used less
CPU per fragmented reply than both wide launches in only three
rounds of eight per placement. They used less proportional memory
after ordinary GETs in six shared rounds and all eight apart.
That small difference is compatible with smaller slots but PSS
does not identify the allocation. The throughput and tail changes
reversed between placements. No consistent ordinary win or single
cause for the §638 result follows. The same packed executable's
shared median changed from 39,791 GET/s in §638 to 29,906 here.
Compare both layouts and stock together on a quiet machine
before attributing that movement to layout. Leave #291 open.

## Reproduction

Linux x64, Python 3.12.14, Blood 0.0.19 (5e13f0cd). The native
wide build passed six tests, check and lint with unused-effect
advice. The packed executable and Go 1.27.5 client are the exact
§638 builds, matched by full SHA-256. Reviewer `root` independently
checked the source transformation and traces at 55d1b32b.

```sh
source env.sh
m=bench.blood.resume.layout
python -B -m "$m.source"
python -B -m unittest "$m.test_layout" bench.blood.resume.packed.test_packed
python -B -m "$m.replay"
```

Use full Git history for the source check and builds. For new
observations isolate loopback, reserve 18097 and serialize all
captures. The host denied network namespaces, so we used an
exclusive lock. Other compilers shared the host. Fresh reports
check consistent build IDs across launches and guards. Bundled
replay additionally pins both server and client hashes.

```sh
out=$(mktemp -d)
python -B -m "$m.source" --build "$out"
python -B -m tests.server.partial_heads.client "$out/load"
taskset -c 0,1 python -B -m "$m.run" guards "$out" > "$out/guards.log"
for mode in shared apart; do
    taskset -c 0,1 python -B -m "$m.run" "$mode" "$out" > "$out/$mode.jsonl"
done
python -B -m "$m.run" report "$out"
taskset -c 0,1 python -B -m "$m.phase" "$out" > "$out/first.jsonl"
taskset -c 0,1 python -B -m "$m.phase" "$out" --reverse > "$out/reverse.jsonl"
```
