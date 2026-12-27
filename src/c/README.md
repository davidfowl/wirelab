# Starting the C server

[Issue 333](https://github.com/davidfowl/wirelab/issues/333) tracks the four stages.
The reader is in development. No listener or handler is available yet.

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
a nonzero exit status. The scanner proof also requires CBMC on PATH. If LeakSanitizer reports tracing, repeat on an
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

## Reproduce the first reader checks

Run these from the repository root after loading the environment. The trial
used Lean 4.19.0, GCC 14.2 and CBMC 6.11.0 on Linux x86-64.

```sh
python3 tools/generate.py
git diff --exit-code -- src/c/policy.h
src/c/check.sh
src/c/prove.sh
```

The scanner saves complete lines as offsets in a fixed 65,536-byte section.
The checked cursor records consumption of the current fragment. One optional
leading CRLF counts toward input consumption and is discarded before the
request line. Trailer mode has no optional leading CRLF. The first empty
line there ends the section.

Use `wl_head_read` for requests. `wl_scan_section` checks structure alone
and cannot decide when to refuse a line. The [early refusal cases](../../tests/library/early_refusal.py)
require a response after a complete invalid line even when the peer never
finishes the head. The C tests feed a byte at a time and assert the first
result other than `WL_MORE`, including the case where a later error takes
priority over a pending 417. HTTPS refusal and listener-specific limits
remain decisions for the connection layer. The option parser uses the
[Invitation](../../lean/Invitation.lean) fold after checking member syntax.

The first trial matched 256 deterministic [Frame](../../lean/Frame.lean)
reports in each of four builds. Seed 333 covers GET and POST, simple paths,
localhost or missing Host, truncation, binary bodies and pipelined suffixes.
The comparison uses only the overlap with Frame. Its 8 KiB head and 1 MiB
body caps differ from the server limits. The original driver counted fixed
bytes itself. It now feeds the production body reader, so a consumption
error in that code affects the comparison. No connection is involved.
The C tests separately cover all 100 version pairs, all octets before and
after CR, split reads, framing field combinations and section limits.

[ChunkStream](../../lean/ChunkStream.lean) supplies another 48 observations.
At each prefix of its binary example, compare the delivered bytes and the
completion flag. The final CRLF must arrive before completion. The example
has no trailer fields. Independent C tests check trailer ordering, trimming,
forbidden names, early EOF, pipelined bytes and framing costs one byte
below, at and above 1 MiB. Each payload span borrows at most 8 KiB from the
current input. Callers must finish using the span before refilling the buffer.

Target checks include [authority cases](../../tests/framing/authority.py)
and percent escapes. A valid Host is still required for HTTP/1.1 when the
absolute URI supplies a different authority. The IPvFuture table comes from
[Literal](../../lean/Literal.lean). IPv6 uses libc's inet_pton. These are
reader tests. The socket suite still needs the C listener.

### What the proof establishes

[The harness](prove_scan.c) checks one arbitrary step of the actual section
scanner and one independent cursor read. The section starts with ordered
offsets bounded by 65,536, at most 100 fields and at most one request line.
The zero state meets those conditions. Each transition preserves them and
any new span lies within the written prefix. The cursor starts at or before
its end in an array of 65,536 bytes with a logical length no larger than
the array. It advances exactly once on a successful read and stays put on
exhaustion. The trial passed 213 properties. Using symbolic arrays avoids
expanding a 64 KiB array into individual bytes for the solver.

[The body harness](prove_body.c) checks the size and delimiter transitions
and the span arithmetic of the payload step. It assumes the cursor is
nonempty for the payload step, the remaining bytes fit the decoded budget
and the framing counters are within their phase bounds. It checks the
returned block against the available input, remaining bytes and block limit.
It also checks the 16 MiB decoded and 1 MiB metadata budgets. With
`--drop-unused-functions`, 194 properties passed. The original CBMC run
listed 487 including functions unreachable from this harness. Use the
named assertions to judge coverage, as the totals include pointer checks.

[The field harness](prove_field.c) passed 124 properties. Given arbitrary
section counters, an index and a candidate span, a successful line cursor
stays within the section. Starting at any possible colon in that line,
the accepted name is nonempty and the value ends at the original end.
This checks the boundary arithmetic independently of token recognition.

The argument assumes a live, readable input allocation, distinct writable
scanner state, exclusive access, valid C boolean values, and a compiler
preserving C17 semantics on the modeled target. It does not check compiler
output, the caller's ownership, or the syntax and framing passes. The full
reader proof remains open.

### What changed during the port

The shared Lean tables transferred directly. The server exception for
HTTP/1.0 and the single leading CRLF required separate handling. A check of
the version table alone would miss the exception. The existing
[framing cases](../../tests/library/framing_edges.py) clarified both
decisions, so the C tests check the caller as well. The older Frame model
cannot establish authority selection, request admission, chunk handling,
reuse or handover. Keep those obligations separate when recording results.
