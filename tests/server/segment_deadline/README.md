[Blood streaming responses](../../../src/blood/README.md) / [#188](https://github.com/davidfowl/wirelab/issues/188)

# What does a late write tell the producer?

The transport can accept all of `abc` while the callback is waiting. If the final send completes at the deadline, Blood now returns **false** from the producer's write. A later write, even an empty one, also fails. The producer cannot restore the connection by returning true.

At [c0f460c](https://github.com/davidfowl/wirelab/blob/c0f460c/src/blood/response_stream.blood) the writer checked time before sending. The exchange checked again after the producer returned. Those checks stopped a successor but let the producer observe success in between. All 26 prior response schedules passed on that code. The first added fixed-length case failed at the assertion inside the producer.

## What changed?

[write_segment](../../../src/blood/response_stream.blood) leaves failure set until a nonempty transfer has passed its final clock and task-cancellation samples. Only then does it debit a declared length and report success. Empty writes still check admission and do no I/O. A stop after the last sample can go unseen until a later operation. An uncooperative callback can still block progress.

The absolute write budget is local policy. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) determines how a recipient recognizes completion. A peer can see the complete fixed-length message even when the producer observes failure. A chunked message without the last chunk is incomplete under [§§7.1 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8). Never retry on the assumption that false means zero bytes were delivered.

## Ten new schedules

[The scripted transport](../../library/blood/window.blood) accepts both vectors in full. The [test clock](../../library/blood/response_writes.blood) charges a millisecond per accepted byte. A second GET already waits in the input buffer. Each row runs once with a fixed length of three and once with unknown length. The last segment byte arrives at 78 ms for fixed length and at 92 ms for chunked framing, including the final CRLF of the data chunk.

| Deadline or stop | Producer sees | Fixed length | Chunked |
|---|---|---|---|
| Completion minus one tick | false | ResponseTimeout | ResponseTimeout, no last chunk |
| Exactly at completion | false | ResponseTimeout | ResponseTimeout, no last chunk |
| Completion plus one tick | true | Both requests complete | Last chunk sent, timeout before flush |
| Whole message plus ten ticks | true | Both requests complete | Both requests complete |
| Cancel task after byte acceptance, before send returns | false | Cancelled | Cancelled, no last chunk |

All rows check the exact output, callback count, flush count and exchange outcomes. Both cancellation schedules hold a real scoped task in the simulated send. The first test fixture left its flag set during cleanup and timed out after 30 seconds. The corrected hold clears itself before returning the accepted count so cleanup can read with cancellation masked.

## Which mistakes can escape?

[Lean](Segment.lean) specifies admission independently of wire encoding. It checks success and failure, fixed-length accounting, sticky failure across arbitrary further writes, and the equality case that a final-only check misses. Time is monotone and shared, writes are sequential and a successful transfer includes framing.

[The extractor](proof.py) reads pre-optimization Blood IR for the checks executable. It requires the [control flow](guard.template) from the last transfer call through the two refusal returns, the optional debit and success return. It checks the same clock and cancellation functions as at entry. For all five definitions including live and scripted clocks it decodes the unsigned comparison. Given successful entry and transport of a nonempty segment, Lean checks the resulting decision against the independent rule. Changing unsigned greater-or-equal to greater breaks the theorem. The structural check also rejects a bypass, reversed cancellation branch, swapped operands, zero debit or false success result.

The extractor trusts the compiler's export, representation, field offsets, clock and cancellation operations and the translation of those branches. It does not establish that every path reaches the send, that earlier code preserved the remaining length, or that optimization and native execution preserve the IR. [The separate fit check](../../../evidence/check-stream-length.py) covers the initial comparison.

Reviewer `replay151` reproduced the deadline failure on a strict-greater build at [7d8132d](https://github.com/davidfowl/wirelab/commit/7d8132d). Omitting the cancellation check still passed 34 cases. The added cancellation schedules catch that change. The reviewer independently reproduced all 36 at [ac0a0ae](https://github.com/davidfowl/wirelab/commit/ac0a0ae) and found a changed success return escaped the initial IR check. The template now includes that return. A debit before the final send still lies outside this check. Once the writer fails, the producer cannot directly inspect its private remaining count.

## Reproduce

Run from the repository root. [The mutation test](mutation.py) builds private copies and requires all 26 original checks to pass before the changed builds fail at the producer assertion. A build error, timeout or unrelated assertion does not count.

```sh
source env.sh
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
tests/library/blood/checks --response-writes
tests/library/blood/checks --late-reads
python -m tests.library.outcomes Blood
lean tests/server/segment_deadline/Segment.lean
python -m tests.server.segment_deadline.proof
python -m tests.server.segment_deadline.mutation
python evidence/check-blood-repeat.py --install
python conformance/suite.py conformance/project.json --servers-only Blood
```

On this Linux host both independent wire builds produced SHA-256 `bc2349ff9c21e200376e6a3c87d4c21b7d356e8a4487e89a1ae5fb1fcdc8d6e6`. The 48 policy answers matched Lean. All 3,908 selected server cases, 54 outcome schedules and 36 late-read schedules passed. The server-only command excludes duplex. The separate [Blood duplex checks](../duplex/blood) and their completion mutation passed.

The separate `python -m tests.library.idle_slots blood` run lost client 3's follow-up 39 to EOF. Verification to send took 96.96 ms, attempt to EOF took 14.60 ms and send attempts were 160.56 ms apart. The unchanged repeat passed with a longest pause of 98.95 ms. This GET uses the buffered example. There is no worker trace for that failure. Keep the original thresholds and the open progress question in [#4](https://github.com/davidfowl/wirelab/issues/4).

## Can a stop race the final samples?

A nonempty write that already passed entry and transferred its bytes
must refuse success if the post-send clock reaches the deadline or
the following cancellation sample sees a stop. A stop after that
sample can still race the return. Likewise, the clock may advance
between the two checks. A later exchange check cannot repair a
success already reported to the producer.

Run `python -m tests.server.segment_deadline.race` with the pinned
TLC jar. [SegmentRace](SegmentRace.tla) starts just after acceptance
of one nonempty segment. The monotone clock can move from before to
equal to past the deadline. A stop is sticky. `Clock` and `Poll`
represent the two reads in `write_segment`, short-circuiting on expiry.
In the old control these are observation points with no effect.
The producer ignores failure and returns true. `Recheck` and `Finish`
represent the separate reads in `produce_response` before the tail.
Reviewer `review139` noted that combining them hid a possible tick.
Passing that guard says nothing about when the tail or flush completes.

TLC reached 53 distinct states with the current rule. The old rule
passed the exchange guard check in 68 states but failed at the producer.
The [runner](race.py) checks that counterexample, equality and omitted
cancellation. It also requires traces where the producer succeeds but
a subsequent stop or tick blocks the exchange. Progress requires weak
fairness of the worker and assumes the producer returns. Stuttering
without fairness fails. No retries, transport errors or other concurrent
writes are modelled. This is a hand mapping to the two guard pairs.
The IR check and ten schedules above cover the writer separately.

### Integration replay

At [84b588a](https://github.com/davidfowl/wirelab/commit/84b588a) reviewer
`review139` independently reproduced the 36 response-write cases,
Lean and all eight TLC results. Both fresh wire builds here produced
`3b26a644779dfb03a8dc23687d96d25db3e50c3b00e4c092775d96f665d0141c`.
Their 52-file manifest was
`d33c05f4289e365d65390e6bddc92bf82cab0f02be611ff8897fb9cae00835c6`.
The wire digest differs from the earlier one despite unchanged Blood
sources. We have no explanation for the binary difference across hosts.
All 48 policy answers agreed with Lean. The first conformance invocation
lacked the example and store executables. After those builds finished,
all 3,908 selected cases passed. The idle run's longest busy-client
pause was 52.79 ms. That does not resolve the earlier loss.

The direct wire binary also matched this host's **pre-change** build.
Its [fixture](../../../src/blood/fixture.blood) runs its own session.
Neither that digest nor the policy answers distinguish this change.
The [producer checks](../../library/blood/response_writes.blood) do.
The integrated checks executable had SHA-256
`4e41f4076c5e02f1d3c3c1b757724c612e6ecbfe9c68644833a60a370f12d460`.
Removing both post-send checks preserved all 26 original cases but
failed the new producer assertion at line 180. The equality-only and
omitted-cancellation changes each failed there independently.

The wider run then lost Blood client 5's follow-up 6. The isolated
repeat lost client 7's follow-up 18. Both saw EOF.

| Run | Previous verification to send | Send to failure | Between sends |
|---|---:|---:|---:|
| Wider | 60.24 ms | 80.27 ms | 314.21 ms |
| Isolated repeat | 81.92 ms | 3.23 ms | 129.82 ms |

These intervals bracket client work. There is no worker stamp or queue
sample on these connections. The buffered GET never invokes this
producer. Keep [#4](https://github.com/davidfowl/wirelab/issues/4) open
and distinguish the controlled selection window in
[#191](https://github.com/davidfowl/wirelab/issues/191).
