# Can compiler contention explain the first unexpected writer report?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) remains open.

The [listener priority experiment](share/) saw opposite results for writer 3
behind the same error. Ten of 18 loaded attempts passed. All 17 actual
stops received the expected writer 2 report first.

The [extended same-CPU series](late/) follows both writers beyond the
first unexpected report and retains a separate missed grace deadline.
In the original shutdown trial the client read all 16 MiB and EOF on
connection 2, then received `interrupted 3` where it expected `written 2`.
All 36 unforced stops passed, including 12 under compiler load.
All 12 received `written 2` first.
The [forced cases](controls.jsonl) reproduce the original message after
two different results on connection 2.

## Who was waiting?

The [portable schedule](../../../../../conformance/shutdown.py) pauses
three 16 MiB responses. Keep 1 paused, resume 2 and then 3. Each resumed
read must finish with the right bytes, EOF and a successful report.
Both share 1,000 ms from the client's stop request. The existing
2,000 ms stop allowance and restart checks still apply.

Pin the compilers to one CPU. Run each pair of ordinary and traced .NET
adapters three ways. The [first run](one.jsonl) and [reverse](two.jsonl)
each include six stops before, six during and six after the two builds.
Alternate order within an episode and reverse the entire placement order
in the other. The Linux host had four CPUs of quota. These are short
development trials. Stops in a build share load and are correlated.

| Endpoints on the compiler CPU | Stops during builds | Client runnable wait in read 2, ms | Server final check 2, ms | Client observed report 2, ms |
| --- | ---: | ---: | ---: | ---: |
| Server | 4 | 0.000–0.185 | 77.10–82.51 | 92.88–346.47 |
| Client | 4 | 63.15–222.25 | 111.69–195.05 | 120.96–268.87 |
| Both | 4 | 43.11–260.35 | 86.90–396.49 | 80.46–492.49 |

Ranges span both orders. The final check is available on the two
instrumented trials per row. The report observation is the end of
the client's control-line read. Times start at the client's stop
request except runnable wait, which is the change in the client's
Linux scheduling counter over the body read. It excludes time asleep
and time awaiting the report. Subtracting it cannot give server CPU.

In reverse trial 8 both endpoints shared the compiler CPU. The server
started arming grace at 86.92 ms, observed the transport return at
396.24 ms, passed its final check by 396.49 ms and returned from printing
at 442.83 ms. The client observed EOF at 491.84 ms and the report at
492.49 ms. It spent 21.07 ms executing and 260.35 ms runnable in the body
read. The slowest client wait in this experiment still left time for 3.

On all twelve loaded trials the unread pipe held ten bytes at the
sample before reading report 2. The subsequent read identified that
line. A byte count alone cannot identify a writer. The CPU counters
for both compiler processes advanced around every loaded body read.
They include waited children and may be charged late. They establish
progress in the sampled intervals, not simultaneous execution.

## What evidence can distinguish the two outcomes?

| Forced ordering | Body 2 | First line | Later line for 2 |
| --- | --- | --- | --- |
| Wait before the final write check | Full and EOF | interrupted 3 | interrupted 2 |
| Pass the check, then wait before printing | Full and EOF | interrupted 3 | written 2 |

Both orders were checked twice, in [forward](controls.jsonl) and
[reverse](reverse.jsonl) order. The ordinary host has no such gates.
Keep these witnesses out of the twelve loaded stops. The [TLA+ model](../runtime_async/report/model/)
checks both outcomes. Its bounded search cannot identify a historical cause.

[First.lean](First.lean) treats a complete line's publication time as a
point between entering and returning from its print call. Given FIFO
delivery, two nonoverlapping intervals force an order. Overlap, including
a tied clock tick, admits both orders under those assumptions, even for
the same body. The [replay](replay.py) compares Lean with every ordered
pair of observed writer lines on the diagnostic host. It also runs the
[existing unread-byte check](../runtime_async/report/Order.lean).
Lean checked 132 pipe samples and 66 pairs across 18 unforced
diagnostic stops and four controls. The recorded print intervals
forced all 66 orders. The proofs assume comparable clocks, intact lines
and one reader.
They do not prove console atomicity or .NET scheduling behavior.

## What changed in the diagnostic?

The old [test-copy editor](../decision/capture.py) located the final
`Check()` at the end of a class. Adding the two-buffer overload moved
that position and broke the instrumented build with CS0103. The editor
now locates the check immediately after the sampled single-buffer send.
[The regression](test_probe.py) inspects the generated code. At d279f9fd
reviewer `allocation_review` rebuilt the ordinary and instrumented
adapters separately, reproduced the reverse controls and saw the
regression fail with the original editor from 35bd8677. Neither the
shipping listener nor the portable verdict changed.

## Reproduce

From the repository root with Lean 4.19.0 and the pinned TLC jar, replay
the recorded data without running a live server.

```sh
m=tests.server.shutdown.mixed_clock
python -B -m unittest "$m.pressure.test_probe" "$m.pressure.test_pressure" "$m.runtime_async.report.test_report"
python -B -m "$m.pressure.replay"
python -B -m "$m.runtime_async.report.model.check"
```

The new captures used .NET SDK 11.0.101, server GC, Blood 0.0.19 and
the pinned native Rattle toolchain. Use a clean checkout of this change.
The shipping inputs match 35bd8677. The .NET hosts are built once and
checked by hash before and after each episode. Start with the matching
[native build](../../../../../src/rattle/README.md) in the same checkout.
Use a fresh directory outside the source tree for the two episodes.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.mixed_clock
d=tests/server/shutdown/mixed_clock/pressure
out=$(mktemp -d)
mkdir "$out/plain"
git archive HEAD src/csharp tests/library/csharp Directory.Build.props global.json | tar -xf - -C "$out/plain"
(cd "$out/plain" && dotnet build tests/library/csharp -c Release --disable-build-servers)
python -B -c "from $m.runtime_async.report.capture import prepare, Path; import sys; prepare(Path(sys.argv[1]))" "$out/traced"
suffix=tests/library/csharp/bin/Release/net11.0/Checks.dll
apps=("$out/plain/$suffix" "$out/traced/$suffix")
base=$(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch info execution_root)
python -B -c 'import json,runpy; p=runpy.run_path("evidence/check-rattle-plan.py"); print(json.dumps(p["query"](p["PROJECT"])))' > "$out/graph"
bash "$d/prepare.sh" "$out/one" "$base"
bash "$d/prepare.sh" "$out/two" "$base"
python -B -m "$m.runtime_async.report.capture" "${apps[@]}" --controls > "$out/controls.jsonl"
python -B -m "$m.pressure.capture" "${apps[@]}" "$out/one" "$out/graph" > "$out/one.jsonl"
python -B -m "$m.runtime_async.report.capture" "${apps[@]}" --controls --reverse > "$out/reverse.jsonl"
python -B -m "$m.pressure.capture" "${apps[@]}" "$out/two" "$out/graph" --reverse > "$out/two.jsonl"
python -B -m "$m.pressure.replay" "$out"
```

Use exclusive ephemeral loopback ports. The host here denied network
namespaces. [Preparation](prepare.sh) reuses the pinned dependencies
and matching library inputs. The experiment runs the audited library
theorem action and Blood checks build with fresh output paths. This
measures build contention. It does not establish a clean bootstrap or
a new server verdict. Preserve nonzero exits and every captured row.
An incomplete row or an unfamiliar failure can prevent classification.
Never infer a successful write from a missing observation.
