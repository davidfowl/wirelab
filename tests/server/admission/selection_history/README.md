# What happened to the connections that kept working?

[Issue #227](https://github.com/davidfowl/wirelab/issues/227) revisits the
first two [runqueue captures](../client_runqueue/). Of **79 successful
idle claims, 53 clients still verified the next reply**. On 52 the
worker logged a positive receive while rechecking input. One logged a
positive original read. The remaining 26 clients got EOF. These counts
describe observed paths. They cannot establish how many replies would
have been lost without the recheck.

Both [first](results.jsonl) and [repeat](repeat.jsonl) histories came
from the original raw logs. All 32 launches reproduced their saved
summaries. Each launch used 128 clients, an initial GET and 40 planned
follow-ups per client plus a separate waiter. Nine whole-GET launches
failed. Across both schedules there were 167,426 verified incumbent
replies, 26 failures and 484 unattempted GETs. All selections were on
whole GETs. No split-GET launch lost a reply.

## Could the attempt time predict the result?

The watcher logs a candidate immediately before its atomic swap and
logs the result afterward. Each row places that interval relative to
the client's verification of its **previous** response and the start
of its next send. There were no overlapping or tied intervals here.

| Swap interval | Rejected, reply | Claimed, original read | Claimed, recheck | Claimed, EOF |
|---|---:|---:|---:|---:|
| Before verification | 0 | 0 | 0 | 1 |
| Between verification and attempt | 0 | 0 | 49 | 23 |
| After attempt | 14 | 1 | 3 | 2 |

In the first capture, block 4, restore arm, three clients began
follow-up 20 before their candidate markers in the same scan. All
times below are milliseconds relative to each client's own marker.

| Client | Attempt | Return from send recorded | Worker observation | Outcome |
|---|---:|---:|---|---|
| 17 | −80.122 | +383.482 | Canceled read at +67.413 | EOF |
| 39 | −97.461 | +405.084 | Canceled read at +67.553 | EOF |
| 50 | −18.507 | +46.648 | Positive read at +271.107 after recheck | Verified |

The first two return markers came after send shutdown. The Python
thread may run late on either side of the system call. Neither marker
dates delivery to a worker. A later attempt can still get a reply.

## Can one cutoff on the client pause separate the outcomes?

Each triple below shares a poll, scan tick, follow-up number and
swap interval class. Each swap succeeded between verification and
the next attempt. Values are client pauses in ms, from previous
verification to attempt. For either direction of a threshold, the
middle observation contradicts at least one endpoint.

| Capture and block | Arm | Follow-up | Verified | EOF | Verified |
|---|---|---:|---:|---:|---:|
| First 3 | Restore | 12 | 138.666 | 204.836 | 272.801 |
| First 4 | Queue | 33 | 404.727 | 465.607 | 580.330 |
| Repeat 2 | Queue | 15 | 114.266 | 121.766 | 126.935 |
| Repeat 2 | Restore | 19 | 212.980 | 222.126 | 228.149 |

[Replay](report.py) invokes the [Lean theorems](../driver_retirement/Order.lean)
on unrounded nanoseconds. We also check the reverse pattern, EOF then
a reply then EOF. The theorem assigns true to the outer observations.
Exchanging the labels preserves the single-cut property. Replay takes
one witness per direction per launch, preserving the original EOF order.
In the first capture, block 4, queue arm, follow-up 33, the reverse
pattern spans pauses of 465.607, 580.330 and 591.919 ms.

## Would the server's idle age separate them?

Consider three successful claims on the **same poll** in block 3 of
the [new capture](integration.jsonl), restore arm, follow-up 36. All
three swaps fell between verification and the next attempt. The
[regression](test_report.py) selects these three clients explicitly.
The general report prints one of several matching triples for this poll.

| Client | Pause (ms) | Server age (ticks) | Outcome |
|---:|---:|---:|---|
| 88 | 208.368 | 168 | EOF |
| 125 | 213.425 | 168 | Verified after a positive recheck |
| 14 | 239.008 | 175 | EOF |

Clients 88 and 125 share the poll, scan tick, idle age and request
number. [Age.lean](Age.lean) checks both age floors and proves that
no deterministic function of those four inputs predicts both outcomes.
Moving one idle mark by one tick broke the equality check. The watcher
can still use age to decide **eligibility**. The eventual outcome also
depends on what the worker reads.

| Capture | Decision intervals | Equal-age pairs with opposite outcomes | Alternating pause examples |
|---|---:|---:|---:|
| First | 36 | 18 | 3 |
| Repeat | 57 | 6 | 2 |
| New | 97 | 4 | 1 |

Several counterexamples share clients, so these counts cannot be
used as independent trials. Replay also matches the interval class in Python.
The proof assumes that event identities, clocks, and outcomes are joined
correctly.

## Where did the short pauses go?

The [new summary](integration-summary.jsonl) at `8388782` verified
83,488 incumbent GETs, recorded 34 EOFs and left 446 unattempted.
Of 46 successful claims, 11 were followed by a verified reply after
rechecking input, one by a verified reply on the original read and
34 by EOF. All 51 rejected selections were followed by verified replies.
The 16 launches used Linux, client CPU 2 and server CPU 4.

The original replay stopped on three rejected selections. The client
summary keeps successful pauses of at least 100 ms. The server uses
100 ticks since its own idle mark. These clocks have different endpoints.

| Block | Queue client | Follow-up | Client pause (ms) | Server age (ticks) |
|---:|---:|---:|---:|---:|
| 1 | 26 | 24 | 49.883 | 162 |
| 1 | 121 | 19 | 31.265 | 172 |
| 4 | 109 | 14 | 32.464 | 104 |

For client 121 the server scan preceded the client's verification of
the preceding response. For 26 and 109 the next attempt had already
started before the scan tick. The watcher saw a newer idle stamp at
all three swaps. The extractor now retains the missing sleep, timestamps
and counter samples in the history's `short` field. Replay checks those
samples against the original client events. It rejects omissions,
duplicates, changed times and attempts to replace an original interval.
The summary and progress thresholds are unchanged.

## Check the retained worker histories on Linux

Use the repository Python and Lean toolchains. All three reports **exit 1**
after the evidence checks. The unchanged progress gate retains four,
five and four failed launches respectively.

```bash
source env.sh
d=tests/server/admission/selection_history
m=tests.server.admission.selection_history
python -B -m unittest "$m.test_report"
python -B -m "$m.report" "$d/../client_runqueue/results.jsonl" "$d/results.jsonl"
python -B -m "$m.report" "$d/../client_runqueue/repeat.jsonl" "$d/repeat.jsonl"
python -B -m "$m.report" "$d/integration-summary.jsonl" "$d/integration.jsonl"
```

For a fresh [runqueue capture](../client_runqueue/#reproduce-on-linux), save its
summary even on loss. With the raw directory in `raw` and that summary
path in `saved`, write a separate history for later review.

```bash
out=$(mktemp -d)
python -B -m "$m.extract" "$raw" "$saved" "$out/history.jsonl"
python -B -m "$m.report" "$saved" "$out/history.jsonl"
```

[Extraction](extract.py) checks the full summaries and queue pressure
against raw logs before retaining every candidate, decision and failed
client's socket history. Compact replay trusts extraction for omitted
clients, port ownership and original counts. It uses [#225 pairing](../repeat_selection/)
and checks the entire sequence of idle reads and completed server writes
on each retained connection. It requires a whole GET per positive idle
read, a send completion marker for each selected follow-up and an exact
match to the retained verification and attempt timestamps. It checks
losses against the original worker records. A split selection, a partial
read, a terminal selection without a next
attempt or missing loss attribution needs separate analysis. Keep the
history even if replay stops there. The third #220 capture lacked raw
logs here. The new capture is a separate run. The older two-candidate
loss remains unresolved. Keep [#4](https://github.com/davidfowl/wirelab/issues/4)
open.
