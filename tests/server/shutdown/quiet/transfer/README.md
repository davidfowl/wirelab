# Can a server drain while it still owes a reply?

A client sends a four-byte POST, receives 100 Continue and pauses after
`ab`. The next byte wakes a worker. Stop arrives after the worker takes
the upload and before it registers the connection. For an instant neither
the seat nor the worker slot shows that the server still owes a response.

The [shutdown rule](../../../../../spec/SHUTDOWN.md#who-owns-an-upload-while-it-changes-hands)
now requires the admission count to reach zero as well. The connection
keeps its place while the worker reads `c` and parks again for `d`.
[Issue #339](https://github.com/davidfowl/wirelab/issues/339) also exposed
a separate problem in the test driver. It sent stop twice. The second
write could hit a closed pipe even after a complete response. We now
send it once and check the events, totals, outcome and process exit.

## Force the handoff

[The probe](probe.py) inserts a gate into disposable native builds of
both listeners. It pauses the worker outside the room lock until the
monitor decides whether to wait. Each build runs twice with 1,500 ms
of grace. The client can send the last byte only after the worker parks
again and the listener is still running.

| Last byte | Original decision | With the admission count |
|---|---|---|
| Ready to send | Drained, EOF without a reply or completion, 0.70 ms | 200 with `ok`, EOF, Completed and Drained, 148.05 ms |
| Withheld | Drained, EOF without a reply or completion, 0.48 ms | Cancelled and TimedOut, 1,555.99 ms |

[Elapsed time](results/probe.jsonl) includes observing process exit. The
driver allows 1,000 ms for observation after expiry. These times do not
measure the internal expiry instant. The probe requires the original
listener to fail in the predicted way. Its gates are absent from the
shipping library.

Reviewer `allocation_review` ran the same probe in a separate checkout
of 3f00a95f using the same binaries. Both original schedules drained early
(0.77 and 0.44 ms). The changed build waited in both (148.48 and 1,500.83
ms). The reviewer also checked that seven deliberately broken reports
or exits failed. This reproduces the observation independently of the
first driver process while sharing the compiler output.

## Repeat without gates

Both adapters ran with the same corrected driver. Each round submitted
eight jobs concurrently, reversing submission order on alternate rounds.
Each build ran an upload and a large reply in buffered and streaming modes.
A reply case includes both a complete 8 MiB read and an expiry schedule.

| Run | Original (da78d377) | Changed (3f00a95f) |
|---|---:|---:|
| [10 rounds](results/paired.jsonl) | 40/40 | 40/40 |
| [20 more](results/paired-repeat.jsonl) | 78/80 | 80/80 |

The repeat exited nonzero. The original streaming reply had the wrong
body in round 1 and the buffered upload ended early in round 9. An earlier
exploratory run stopped on a wrong original reply after 14 successful
rows, before we recorded that failure as a row. See also the
[observations with the original driver](../README.md#other-checks-and-remaining-gaps).
Only the gated upload establishes the cause. These samples cannot assign
every reply failure to the handoff or establish a failure rate.

The changed build also passed 134 outcome schedules, [nine keeper
checks](results/quiet.jsonl) and [24 shutdown and restart checks](results/shutdown.jsonl).
We replayed the audited native actions through library Typing and adapter
Verdict with cached dependencies. Each adapter matched its verdict.
A clean toolchain rebuild remains separate.

After merging 1fa39ac0, we rebuilt the server fixtures, adapters, stores
and examples. Direct checks, consumers, isolation and its negative control
passed. With the host denying a private network namespace we used the
shared loopback port locks. The following server run passed all six required
profiles in each language (374 schedules per implementation), plus 3,486
server handoffs and 48 request body schedules per implementation. It leaves
five client profiles untested per language. The full `verify.sh` run remains separate.

```sh
python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle"
```

## Reproduce

From the repository root on Linux with the pinned tools and TLC available,
run the following at the changed revision. Set BEFORE to a separate native
handler_checks executable built at da78d377. The paired command exits
nonzero on any failed job. Its timing-dependent failures may vary.

```sh
source env.sh
python -B -m tests.server.shutdown.quiet.transfer.model
lean -DwarningAsError=true tests/server/shutdown/quiet/transfer/Occupancy.lean
python -B -m unittest tests.server.shutdown.quiet.transfer.test_driver
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :wire :handler_checks)
after=src/rattle/bazel-bin/handler_checks
cmp "$after" "$after.verdict"
python -B -m tests.library.outcomes --rattle "$after"
python -B conformance/shutdown.py -- "$after" --shutdown
python -B -m tests.server.shutdown.quiet.run "$after"
python -B -m tests.server.shutdown.quiet.transfer.paired --rounds 20 "$BEFORE" "$after"
```

To force the handoff, use the same checkout with the original revision
available in Git. Use a fresh directory for the diagnostic builds.
Omit both build flags to rerun the same pair of binaries.

```sh
work=$(mktemp -d)
base=$(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch info execution_root)
python -B -c 'import json,runpy; p=runpy.run_path("evidence/check-rattle-plan.py"); print(json.dumps(p["query"](p["PROJECT"])))' > "$work/graph.json"
python -B -m tests.server.shutdown.quiet.transfer.probe "$work/gates" --base "$base" --graph "$work/graph.json"
```

[The TLC model](model.md) explores one connection with two reads.
[Lean](Occupancy.lean) shows that any finite sequence of the modeled
transfers preserves an initially accurate count after admission closes.
Neither checks that the executable implements every transition, nor
proves deadline behavior or scheduler progress.
