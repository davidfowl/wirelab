# Did the closing slot expire or did the server read EOF?

The [reverse two-watch example](vacant_probe.md) recorded a client
close and a release 125 ms after output shutdown, without a server
EOF mark. Keep the failed replay. The client clock alone cannot
identify the releasing branch.

RFC 9112 §9.6 requires initiating close after the announced last
response. [The local rule at e19c5f8a](https://github.com/davidfowl/wirelab/blob/e19c5f8a/spec/TEARDOWN.md)
gives the closing peer 100 ms for staged teardown. Under #303 a
closing guest occupies its slot until release. Only credit EOF
to a zero-byte receive. Only credit expiry to the clock check
on a closing guest at or beyond its actual deadline. Preserve
the independent one-second gate from connect to verified reply.

Keep the [eighth-owner control](eighth.md) with one, two and
four watches on the [vacancy experiment](vacant_probe.py).
Start all eight next requests, send the last owner's suffix
at or after 925 ms, verify its closing response and observe
the end of server output. Vary only whether the caller closes
promptly or keeps the peer open through waiter verification.
Expect an EOF and a pass in the prompt case, expiry and a miss
in the held case. Scheduling can change these outcomes. Check
the actual release, seat, response order and reuse separately.
Reverse the order in an independent build. No adjustment to the
original split check or shipping code.

## What the clock can establish

**Six prompt closes met the deadline. Six held peers missed it.**
The difference matters even on a server that accepts immediately
after release. The 925 ms suffix and a full 100 ms drain put a
lower bound of **1,025 ms** on the waiter when all other seats
stay protected. No faster accept can meet the one-second target
on that schedule. This is a controlled counterexample. It does
not explain the ordinary split failures.

When the caller closed promptly, Blood read zero 0.666–17.349 ms
after the drain began. When the caller kept the socket open, the
timer sample occurred 0.025–6.683 ms after the deadline. Publishing
the vacancy after that sample took another 0.072–1.041 ms. In the
slowest held case, 17.290 ms more elapsed from acceptance through
the verified waiter reply. There is no evidence for attributing
all the overrun to the drain timer.

[Forward](release.jsonl) and [reverse](release-reverse.jsonl)
each checked 25 responses per case, including eight reuses.
Reviewer rattle_watches rebuilt from 63e93e89 and the diagnostic,
matched the [pin](release_capture.py) and ran reverse. Both
orders exercised the pre-poll accept on the eighth owner's seat.
The [earlier cross-language controls](eighth.md) used the same
client schedule. Only this Blood build records the release path.

Times are ms, peak RSS is KiB. The columns from Late through Reply
partition the wait after its first 925 ms. Late is the client's
suffix scheduling delay. Arm runs from that attempt to the clock
passed to `begin_close`. Drain ends at the zero read or the sample
that authorized expiry. Free and Accept end at slot release and
acceptance respectively. Reply ends at client verification and
includes scheduling. Process CPU covers the wait, excluding the
subsequent reuse checks.

| Order | Watches | Cause | Late | Arm | Drain | Free | Accept | Reply | Total | Server CPU | Client CPU | RSS |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | Timer | 0.682 | 0.447 | 100.186 | 0.121 | 0.019 | 0.496 | 1026.950 | 29.349 | 1.702 | 2592 |
| Forward | 1 | EOF | 1.261 | 0.505 | 0.666 | 0.009 | 0.013 | 0.137 | 927.591 | 39.391 | 2.189 | 2804 |
| Forward | 2 | Timer | 1.119 | 1.289 | 100.025 | 0.256 | 0.054 | 0.563 | 1028.308 | 58.512 | 12.027 | 2872 |
| Forward | 2 | EOF | 2.160 | 1.327 | 4.849 | 0.006 | 0.099 | 1.573 | 935.015 | 58.462 | 8.179 | 2808 |
| Forward | 4 | Timer | 1.228 | 0.778 | 106.598 | 0.072 | 0.019 | 2.527 | 1036.222 | 113.021 | 6.037 | 3100 |
| Forward | 4 | EOF | 1.054 | 0.159 | 1.091 | 0.007 | 0.016 | 0.536 | 927.863 | 79.232 | 2.020 | 3100 |
| Reverse | 4 | EOF | 10.972 | 7.271 | 17.349 | 0.089 | 0.114 | 1.767 | 962.560 | 375.614 | 45.166 | 3152 |
| Reverse | 4 | Timer | 2.587 | 3.454 | 106.683 | 1.018 | 1.350 | 17.290 | 1057.382 | 158.726 | 26.906 | 3192 |
| Reverse | 2 | EOF | 1.033 | 0.818 | 1.044 | 0.006 | 0.015 | 0.273 | 928.189 | 45.614 | 2.164 | 2912 |
| Reverse | 2 | Timer | 8.681 | 5.851 | 100.092 | 1.041 | 0.065 | 1.063 | 1041.793 | 179.989 | 31.716 | 2912 |
| Reverse | 1 | EOF | 7.246 | 11.699 | 1.544 | 0.162 | 0.266 | 3.059 | 948.976 | 137.492 | 17.501 | 2724 |
| Reverse | 1 | Timer | 1.038 | 0.443 | 100.110 | 0.074 | 0.019 | 0.751 | 1027.434 | 65.089 | 1.726 | 2820 |

## How a release is identified

[Instrumentation](release_build.py) records the input to
`begin_close` independently of the later stamp after output
shutdown. The actual deadline is `guest.until` when vacating.
Only the expiry branch of `look_at_clock` writes its clock
sample, which may predate the table lock. Only `sweep` records
a successful zero read. The next occupant takes both fields and
clears them. [Replay](release_clock.py) matches nine distinct
source ports, eight occupied seats and the previous acceptance
stamp on the waiter's seat. It requires one release mark and
checks the deadline in ns. The worker records first responses.
The final incumbent response and announced close are checked by
the client. All clocks share the same host monotonic timebase.

The [native two-seat test](test_release_clock_native.py) uses
the guarded clock scan with scripted reads. Reviewer blood_hot
checked ten schedules and four mutations. At equality the clock
scan takes expiry even with news pending. Before expiry it may
sweep on news, preserve the deadline on WouldBlock or ask for an
immediate scan when the read budget is spent. The independent
poll-event path can run a sweep before the clock scan, including
after the nominal deadline.

[Lean](ReleaseClock.lean) checks all twelve vectors, proves the
held-case bound and shows why identical clocks can support either
observed cause. Reviewer admission_model checked [413 TLC states](ReleaseClock.tla)
for a single closing seat over three ticks. Five altered rules
failed, including treating a read error as EOF. The model assumes
serialized decisions and accurate marks. It provides no bound
on dispatch latency. A missing mark remains unclassified. The
earlier 125 ms observation still fails the original EOF check.

[Vigil](../../../../spec/vigil/refill_edge.vigil) reproduces the
six deadline violations and six timely handovers in the
[forward](release.trace) and [reverse](release-reverse.trace)
projections. It checks ordering of the recorded expiry and due
marks. The exact 100 ms difference and identity checks happen
before projection. The [tests](test_release_clock.py) retain a
one-nanosecond early timer that would round into the correct tick.
No change to listener policy, configured limits or shipping code.

## Repeat

Use the [native setup](turnover_seat.md#repeat) and exclusive
timing lock. Append `--reverse` to both capture and replay with
fresh paths on the second build. Skip capture for offline replay.
Each replay exits 1 because the original admission gate still
rejects every held case.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.release_build" "$out/clock"
taskset -c 0,1 python -B -m "$m.release_capture" "$out/release.jsonl" "$out/clock"
python -B -m "$m.release_clock" "$out/release.jsonl" --trace "$out/release.trace"
model=spec/vigil/refill_edge.vigil
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
"$VIGIL" judge "$model" "$out/release.trace" --unit ms
python -B -m unittest "$m.test_release_clock" "$m.test_release_clock_native" "$m.test_release_clock_model" "$m.test_eighth" "$m.test_vacant_trial"
```
