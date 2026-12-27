# Starting the C server

[Issue 333](https://github.com/davidfowl/wirelab/issues/333) tracks the four stages.
The C server is pending. This directory currently checks the build environment.

## Before reading an implementation

Record the starting revision, allowed references and experiment role in the claim.
For [the paired experiment](https://github.com/davidfowl/wirelab/issues/332),
the coordinator sets aside cases first and gives each builder a clean checkout
with only their allowed materials. Neither builder sees existing server code.
A builder who has read project guidance cannot supply an RFC-only baseline.
If there is no assigned arm or agreed holdout, report an ordinary port and
exclude its timings from paired results.

This run starts at `17c0eade` as an ordinary port. The claim had no assigned
arm or holdout. We can use the specification, Lean tables, models and public
tests. Start with [the scope](../../spec/NOT-SUPPORTED.md), then
[start lines](../../spec/START-LINES.md), [fields](../../spec/SECTIONS.md)
and [framing](../../spec/FRAMING.md). Compare the decisions with
[Lean](../../lean/Policy.lean) before generating C tables.

## Check the host

From the repository root in Bash, load the [toolchains](../../docs/guide.md#toolchains)
and run the probe before attributing a failure to the reader.

```sh
source env.sh
src/c/preflight.sh
```

Set CC to a compiler executable if needed. Each sanitizer builds and runs
separately. A failed compile, runtime startup or missing Lean tool returns
a nonzero exit status. The proof tool lookup is advisory until the reader
trial selects a tool. If LeakSanitizer reports tracing, repeat on an
untraced host and record both outcomes. Keep all checks enabled.

## What counts as passing

Record a revision, command, result and any skipped checks at each handoff.
The host probe only checks setup. Confirm the C adapter actually ran in
each applicable suite before counting a pass from [verify.sh](../../verify.sh).

| Stage | Evidence to add before marking complete |
| --- | --- |
| Reader | Reproduce generated tables, compare decisions and byte counts with Lean, record buffer proof bounds and compiler assumptions. |
| Connection | Run framing, reuse, interim response, deadline and storage checks through the C handler. |
| Listener | Run socket tests with more quiet peers than workers and with slow readers and senders. |
| Lifecycle | Check stop, address limits, handover and streaming against the shared cases. |

At every stage run warnings as errors and the tests under ASan, UBSan and
TSan. Track applicable public regression cases and C altered builds alongside
the unchanged suites. For release, include the full gate, the architecture
comparison and scale results beside nginx and the other servers.

Copy this into each stage report alongside the [claim update](../../CONTRIBUTING.md#keep-it-visible).
Apply the [publication rule](../../AGENTS.md#protect-unpublished-findings) first.

```text
Stage, revision and elapsed time:
Reused unchanged (link the rule, model or test):
Needed adaptation or a judgment call:
Failed runs by cause (setup, build, test):
What the original checks missed and what caught it:
Improvement and command that demonstrates it:
Skipped checks and next step:
```
