# When did the shutdown miss its deadline?

The [previous 460 stops](CONTENTION.md) left a question open. A partial
reply told us when the reader saw EOF. Did the server cancel before its
own grace expired? We now keep the server clocks on partial and late
replies too.

In two complete series on one shared CPU, **16 of 25 stops with added
compiler load failed**. Ten third replies were partial. Six delivered both
full replies too late. All 20 stops without added compilers passed in these
series. No first report contradicted writer 2's expected success. The
[original incident](https://github.com/davidfowl/wirelab/issues/235)
at writer 2 remains unexplained. A separate interrupted series below
includes two failures without added compilers.

## What used the second?

The driver counts from sending stop. The server starts its timer later.
The driver reads the second 16 MiB body and EOF and checks the second
writer's report before it starts reading the third body. Writer 1 stays
paused. Here are three stops from the [first series](first.jsonl),
block 3, in milliseconds from sending stop.

| Event | Trial 0 | Trial 1 | Trial 2 |
|---|---:|---:|---:|
| Server begins arming timer | 760.5 | 49.7 | 156.6 |
| Transport 2 continuation runs | 988.7 | 413.5 | 525.5 |
| Application observes write 2 success | 1,065.0 | 1,153.0 | 578.1 |
| Client starts reading 3 | 1,228.3 | 1,368.7 | 643.3 |
| Server cancellation callback runs | 1,796.6 | 1,052.3 | 1,160.3 |
| Client sees EOF on 3 | 1,717.7 | 1,437.2 | 1,008.2 |
| Portable verdict | Late | Partial | Late |

- **Trial 0** gave the server a later window. Both writes succeeded
  before its callback. Reader 3 had already missed the portable deadline
  before it started.
- **Trial 1** left 739.5 ms between transport 2's continuation and the
  application observing its success. By the time the client resumed 3
  the cancellation callback had run. It received 4,046,848 bytes.
- **Trial 2** recorded successful application write 3 at 907.2 ms.
  The client received its report at 1,008.7 ms. Timing the server alone
  would have missed this failure.

These stamps bound observations. A continuation can run after the socket
operation completes, a cancellation callback can run after the token
changes and the control reader can run after the line was printed.
The shortest arm-to-callback interval across the 45 stops was 998.1 ms,
within the [existing four-millisecond allowance](CONTENTION.md).
The earliest partial EOF was at 1,215.8 ms. The driver still fails every
miss. We cannot date the underlying kernel events from these observations.

## How often was the client ready but waiting for CPU?

The last two columns are separate medians for the client thread while it
read response 2, from Linux schedstat. Queue time measures time runnable
but waiting to execute. It excludes time blocked on the socket.

| Series | Compilers | Passed | Late | Partial | Client CPU (ms) | Queued (ms) |
|---|---:|---:|---:|---:|---:|---:|
| [First](first.jsonl) | 0 | 10 | 0 | 0 | 24.0 | 15.0 |
| First | 8 | 5 | 0 | 0 | 26.1 | 230.2 |
| First | 12 | 3 | 0 | 2 | 24.6 | 298.0 |
| First | 16 | 0 | 3 | 2 | 23.7 | 410.0 |
| [Follow-up](followup.jsonl) | 0 | 10 | 0 | 0 | 28.3 | 23.0 |
| Follow-up | 16 | 1 | 3 | 1 | 26.9 | 456.2 |
| Follow-up | 18 | 0 | 0 | 5 | 25.8 | 477.6 |

Each block shares five runs of the same build loops. Five controls
precede and five follow all loaded blocks. Blocks are correlated and
the machine is shared. In the first series the shell counters did
not advance while compilers ran. The follow-up sampled direct children
whose process identity stayed the same across each trial. Both Blood
and rustc accrued CPU ticks in all ten loaded trials. This brackets the
whole trial including startup. It cannot establish continuous execution
during the one-second window. The compilers supply load only.

In follow-up block 1 trial 4 the client saw all three reports and a
6,782,976-byte third reply. The final stop line was unobserved. The
[collector](capture.py) keeps the first failure and reads remaining
control lines only within the original stop allowance. No body is
resumed, no retry occurs and the missing line earns no stop credit.

## Can the whole body arrive on a cancelled write?

**Yes.** A [separate attempt](incomplete.jsonl) stopped after its five
initial controls because the host lacked the Linux child-list file.
The follow-up above tracks compiler children directly. Keep the five
controls separate. Three passed, one was late and one delivered all
16 MiB of body 3 followed by EOF and an unexpected `interrupted 3`.
That trial had no added build loops. Other work ran on the host.

The callback ran at 1,017.3 ms. The transport continuation at 1,020.6 ms
reported success and observed cancellation. The application write failed.
EOF arrived at 1,060.2 ms. In the [test assembly](Clock.cs) we then held
writer 3 between transport success and the [last cancellation
check](../../../../src/csharp/HttpResponseBody.cs), keeping the paused
writer's report behind it. All [three controls](third_check.jsonl)
reproduced the complete body and failed write. The control constrains
event order. It does not explain the scheduling delay in the original run.

## Replay and reproduce

From the root on Linux with the pinned SDK, Blood, rustc and TLC installed,
choose an available CPU for the two live series. Run each live command
separately. Any portable failure produces a nonzero exit and stays in
the output. Replay validates the observations, including failed outcomes.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
pkg=tests.server.shutdown.mixed_clock
python -B -m unittest "$pkg.test_drain" "$pkg.test_stop_results"
python -B -m "$pkg.stop_results"
python -B -m "$pkg.model.check"
python -B -m "$pkg.third_check"
python -B -m "$pkg.writer_two" --cpu 2 > first-local.jsonl
python -B -m "$pkg.writer_two" --cpu 2 --followup > followup-local.jsonl
python -B -m "$pkg.stop_results" --first first-local.jsonl --followup followup-local.jsonl
```

The measurements used Linux 6.18.64 x86-64, SDK 11.0.101, Blood 0.0.19
and rustc 1.100.1. The [first driver](https://github.com/davidfowl/wirelab/commit/717c6e1)
and the [follow-up](https://github.com/davidfowl/wirelab/commit/4effe52)
used the same server source. The extra writer 3 control was added after
the unheld builds. Each series records its own traced Checks.dll hash.
The hashes differ across temporary builds. No binary equivalence or
sustained deployment performance follows from these trials.

## Did the ordinary server pass?

We rebuilt three Release projects from separate source archives with
`scripts/build-dotnet.sh`, then ran
`python -B conformance/suite.py conformance/project.json --servers-only ".NET 11"`.
Both runs passed 374 server schedules including 24 shutdown schedules,
48 request-body schedules and 3,486 server handoffs. The test project
built with 14 and 15 warnings respectively. The second run includes
the later listener retry change. We did not rerun contention on that revision.

| Revision | Checks.dll SHA-256 | Http11.dll SHA-256 |
|---|---|---|
| [717c6e1](https://github.com/davidfowl/wirelab/commit/717c6e1) | `4f7982c036cf6163505de7c9fbc088b3b8f68966bdcd0fc91b714a2052f2af2f` | `33ccf9d3032a9af4d9047e9b037dd956f2a0606f151ca459b311bab1f686247f` |
| [5d97877](https://github.com/davidfowl/wirelab/commit/5d97877) | `936a179de6de2f94c7997a5d6be0c94b4f929ccb6e162bec1a07bdfe9f4d81c1` | `69fa8794fd38d3eaca5600299959e96f32f619ec63d26ff7a48d999a90a18a99` |

An independent replay at 7979fc4 caught a gap in the audit. Changing
the portable EOF time to zero left the high-resolution clock consistent.
[The regression](test_stop_results.py) now requires the rounded portable
EOF and report times to respect the earlier observations. This checks a
lower bound. The two clocks sample at different instructions.
