# Who became idle while a handover was draining?

Local #303 policy. A connection already idle when the claimed
donor frees its slot gets the existing bounded handover protection.
A different departure must not extend it. Keep the oldest eligible
selection, the two checks 50 ms apart, the final read, the one
second waiter limit and the original request and connection limits.
RFC 9112 §§9.5 and 9.6 distinguish an asynchronous idle close from
one announced on the final reply. Require the returning GET's
reply on its existing socket.

The single listener writes `moved` on the successful offer and
again on matching departure. The disposable shared directory
writes `turn.moved` on the offer and clears the claim at departure
without moving that clock. Test the interval between them. Preserve
the [two ordinary reuse failures](https://github.com/davidfowl/wirelab/tree/d553c9ba/tests/server/admission/handover/window/watch/batch/qualification/parked).
Those aggregate records lack server marks and cannot identify the
cause of either loss.

Fill eight seats, each with a protected next request. A ninth
client sends a prefix. Finish the donor's request, check its closing
response and keep it open. Finish a second owner's request during
that drain. Require a normal persistent response. Close the donor.
Queue a tenth client. Return on that second connection at 350 ms
or leave it silent. Expect the old directory to retire it before
the return. The change should let it respond and announce closure.
In both schedules check the tenth response within one second and
reuse every surviving connection. Keep all early and late results.
Compare ordinary and marked builds at one, two and four watches
in both orders. This is a bounded socket check.

## A repeatable loss and a fix

**All 12 returns lost their reply on the old shared listener.
All 12 received an announced closing reply on the changed one.**
The first queued client finished within 128.631 ms and the second
within 956.845 ms across all 48 cases, including the silent cases.
All 336 follow-up replies succeeded on the original survivor sockets.

The [driver](move_capture.py) includes a GET before the ninth
client's next prefix. This lets the client verify it has taken the
donor's place before the tenth connects. After checking the donor's
closing response and EOF, the driver completes the second owner's
request and waits 35 ms before closing the donor's socket. Blood's
ordinary short stay has time to finish. The other six owners and
the ninth client have each begun another request. They are protected.
There is only one idle candidate. The client with that connection
uses the [existing reuse check](../../../../tests/server/admission/handover/window/reuse.py).
No peek, retry or new connection can earn a success.

The old directory served the tenth client at least **150.171 ms
before the scheduled return** in every loss. A late wake alone
cannot explain those failures. The returning client's send completed
but reply verification failed and it observed EOF. In the 12 marked
old cases, including six silent cases, the shared handover clock
preceded the idle stamp by 0.242–4.393 ms. The watch gave notice at
age 100.086–101.832 ms and retired the peer at the second check,
age 150.276–152.787 ms.

[The change](release_move.py) takes a clock sample at the vacancy
publication in `vacate`. Under the existing history lock the watch
remembers that sample only when clearing a claim on the same global
slot. The next election takes the later of the claim and release
clocks. A delayed writer cannot roll a newer clock back. No other
watch lock is acquired, and no clock read is added to ordinary
parking or dispatch. Keep the same generation check after election.
An expired but still matching claim counts. A superseded one does
not. The protection period still starts at the **peer's idle
stamp**, so delaying the donor does not restart a 925 ms wait.

In the six marked corrected silent cases the movement clock was
35.298–54.861 ms after the idle stamp. First notice came at age
925.223–926.626 ms, then confirmation at 975.459–976.911 ms.
The six marked corrected returns required no idle retirement.
The marks report elections. They cannot show the exact instant
a client packet arrived or the listener observed a readable socket.

## Cost of protecting the return

[Forward](move.jsonl) and [reverse](move-reverse.jsonl) used one,
two and four watches with eight workers and eight aggregate slots
on CPUs 0 and 1. Reviewer rattle_watches rebuilt from 53e147bb plus
the generator, matched both new hashes, checked both previous hashes
and ran reverse. Old and new here are disposable guarded builds.

Each row combines plain and marked runs in both orders. Return 0
means silent. Times are ms. Wait is connect through verified reply
for the tenth client. Lag is the largest delay before attempting
the 350 ms return. Exchange is the longest successful return from
attempt through verification. CPU is median process time across
the wave including the setup pause and survivor checks. RSS is
maximum server KiB. There are no successful old return exchanges.

| Build | Return | Watches | Min wait | Max wait | Lag | Exchange | Server CPU | Driver CPU | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| old | 350 | 1 | 110.427 | 120.121 | 0.334 | — | 16.769 | 14.959 | 2740 |
| old | 350 | 2 | 111.959 | 146.536 | 0.553 | — | 9.333 | 8.716 | 2844 |
| old | 350 | 4 | 111.730 | 117.371 | 5.620 | — | 11.075 | 10.715 | 3080 |
| old | 0 | 1 | 114.391 | 149.452 | — | — | 8.640 | 7.849 | 2688 |
| old | 0 | 2 | 108.414 | 118.296 | — | — | 5.971 | 4.909 | 2768 |
| old | 0 | 4 | 114.607 | 116.712 | — | — | 6.512 | 4.767 | 3056 |
| new | 350 | 1 | 312.972 | 315.017 | 0.139 | 0.608 | 8.776 | 5.274 | 2704 |
| new | 350 | 2 | 282.877 | 320.889 | 1.731 | 7.972 | 17.598 | 7.982 | 2812 |
| new | 350 | 4 | 305.630 | 324.196 | 0.833 | 9.793 | 46.526 | 13.467 | 3064 |
| new | 0 | 1 | 936.347 | 945.966 | — | — | 33.166 | 6.941 | 2736 |
| new | 0 | 2 | 939.040 | 952.287 | — | — | 39.804 | 14.355 | 2828 |
| new | 0 | 4 | 922.966 | 956.844 | — | — | 93.130 | 14.776 | 3048 |

A silent owner now costs roughly 0.8 s more. In the four-watch
silent cases the server also spent more CPU while waiting.
The narrowest observed margin was 43.156 ms. The sample does
not establish a worst-case bound or an active throughput win.

[Public, crowded, full and paired checks](move-gates.txt) passed
at all three widths. The store passed [12 full](move-full.jsonl)
and [eight uneven](move-skew.jsonl) cases with 512 subsequent GETs
per case, plus 84 ordered pairs, three EOF controls and 384
interleaved responses. Even with 65 arrivals the longest verified
wait was 328.716 ms. The [original split check](move-split.jsonl.gz)
passed 10/12. The two untraced misses took **1013.016 and 1007.684 ms**.
All six traced cases passed. Keep the release gate open. These
observations cannot show that this fix caused the split results.

## Checks on the decision

Reviewer blood_hot drove the [emitted directory](test_release_move_native.py)
through 21 schedules. The original retired the peer too early. Five altered builds failed on unrelated departures,
local indices, an ignored release, a one-nanosecond early notice or
overwriting a newer offer. The fixture uses a scripted clock.
The actual publication call is checked by source inspection and
the socket trials above.

[Lean](ReleaseMove.lean) proves the intervening idle case, clock
monotonicity for a matching release, the unrelated case and the two
age boundaries. [Replay](move_replay.py) checks the observed notice
and confirmation pairs. Using the donor's close start as a lower
bound on matching release would block every old first notice on
these fixed timestamps. This assumes the donor kept its claim and
the release followed that close. It cannot predict later scheduling.

Reviewer admission_model checked [280 TLC states](ReleaseMove.tla)
and seven mistakes with one donor, an intervening peer, one possible
replacement claim and a racing epoch change. This abstracts claim
expiry and election age, assumes no wrap or reuse of the same seat
before its vacancy and gives no wall-clock guarantee. [Vigil](../../../../spec/vigil/refill_edge.vigil)
checks the old and unrelated departure mistakes. It reproduced all
12 lost returns and the tenth-client deadline verdicts on the
[forward](move.trace) and [reverse](move-reverse.trace) projections.
The nine other ports, the first wait and the exact worker clocks
are checked separately before projection.

## Repeat

Use the [same setup](natural_vacancy.md#repeat), native Blood 0.0.19,
the exclusive timing lock, a fresh output directory and the pinned
Vigil and TLC tools. Append `--reverse` to capture and replay on
the independent build. Both order replays exit 1 to preserve the
old failures. The separate split replay also exits 1.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" "$out/old" --example
python -B -m "$m.build" "$out/old-marked" --marked
python -B -m "$m.release_move" "$out/new"
python -B -m "$m.release_move" "$out/new-marked" --marked
python -B -m "$m.release_move" "$out/store" --store
taskset -c 0,1 python -B -m "$m.move_capture" "$out/move.jsonl" "$out/old" "$out/old-marked" "$out/new" "$out/new-marked"
python -B -m "$m.move_replay" "$out/move.jsonl" --trace "$out/move.trace"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --release-move --binary "$out/new"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --release-move --binary "$out/new" --split "$out/split.jsonl.gz"
pin=3ba4f706246c8b91fe813ca45324d445c83cac9e32c508c72076792afe2d4013
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
model=spec/vigil/refill_edge.vigil
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
"$VIGIL" judge "$model" "$out/move.trace" --unit ms
python -B -m unittest "$m.test_move_replay" "$m.test_release_move_native" "$m.test_release_move_model"
```
