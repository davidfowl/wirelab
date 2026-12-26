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

[Replay](report.py) invokes the existing [Lean theorems](../driver_retirement/Order.lean)
on all 93 intervals and the four triples with unrounded nanoseconds.
They assume correct timestamp attribution and a shared clock. The
100-tick selection rule uses server idle marks and scan ticks. None
of the triples tests a cutoff on that server age.

## Check the retained worker histories on Linux

Use the repository Python and Lean toolchains. Both reports **exit 1**
after the evidence checks. The unchanged progress gate retains four
failed launches in the first capture and five in the repeat.

```bash
source env.sh
d=tests/server/admission/selection_history
m=tests.server.admission.selection_history
python -B -m unittest "$m.test_report"
python -B -m "$m.report" "$d/../client_runqueue/results.jsonl" "$d/results.jsonl"
python -B -m "$m.report" "$d/../client_runqueue/repeat.jsonl" "$d/repeat.jsonl"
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
and counts completed server writes at each selected mark. It requires
the next whole GET, its send completion marker and an exact match to
the original retained verification and attempt timestamps. It checks
losses against the original worker records. An unretained interval,
a split selection, terminal selection without a next
attempt or missing loss attribution needs separate analysis. Keep the
history even if replay stops there. The third #220 capture lacked raw
logs here. Its two-candidate loss remains unresolved. Keep [#4](https://github.com/davidfowl/wirelab/issues/4)
open.
