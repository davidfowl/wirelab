# Starting the C server

[Issue 333](https://github.com/davidfowl/wirelab/issues/333) tracks the four stages.
The library runs on Linux with C17, libc, pthreads and epoll. It serves
HTTP/1.1 through a C handler. TLS and a client are outside this port.
[Build the library](#require-c-in-the-portable-suite) or
[run the example](#run-the-linux-listener).

## Progress on issue 333

These checkpoints are on the [development branch](https://github.com/davidfowl/wirelab/tree/c17-http11-333).
They are separate from release approval and the four landings on main.

| Stage | Branch checkpoint | Evidence |
| --- | --- | --- |
| Reader | [73ce1689](https://github.com/davidfowl/wirelab/commit/73ce1689) | CBMC and Eva checks, 256 Lean frame reports, 48 chunk prefixes and nine altered builds. |
| Connection | [e9ceb0f2](https://github.com/davidfowl/wirelab/commit/e9ceb0f2) | The serial adapter passed 297 server and 28 storage schedules in release and each sanitizer mode. |
| Listener | [1ad28a97](https://github.com/davidfowl/wirelab/commit/1ad28a97) | The epoll adapter passed the same schedules, pressure and socket checks in all four modes. |
| Lifecycle | [acafedef](https://github.com/davidfowl/wirelab/commit/acafedef) | The release adapters passed all six portable server profiles plus request body and handoff probes. |

We repeated the first three stages in separate checkouts after bringing
in main at [e3377cbf](https://github.com/davidfowl/wirelab/commit/e3377cbf).
The [reader](https://github.com/davidfowl/wirelab/commit/4cb08a95),
[connection](https://github.com/davidfowl/wirelab/commit/da79cd75)
and [listener](https://github.com/davidfowl/wirelab/commit/c405d79b)
each passed their own `src/c/check.sh`, `src/c/prove.sh` and
`python3 evidence/check-c17.py`. These were local repeats by the same
builder. Independent reproduction is open.

The portable suite counted **3,908 schedules** across the six profiles
(374), request bodies (48) and handoff (3,486). The public regressions
covered 130 requests for 11 records and 699 coding chains. Those observations
come from development runs as each feature was added. Rerun on the exact
revision proposed for release.

At [10f4fcda](https://github.com/davidfowl/wirelab/commit/10f4fcda),
`src/c/suite.sh` passed all 3,908 schedules and `src/c/check.sh` finished
in release, ASan, UBSan and TSan. That full run preceded the additions below.

At [fdd916fa](https://github.com/davidfowl/wirelab/commit/fdd916fa),
the IPv4 mapping and IPv6 /64 checks and a live IPv6 loopback quota
test passed in release, ASan, UBSan and TSan. At
[cbc81449](https://github.com/davidfowl/wirelab/commit/cbc81449),
the updated scanner and connection tests passed in those four modes.
Two runs caught all [18 local changes](../../evidence/MUTATION.md#c17-progress-on-333).

The [seven altered listeners](../../evidence/MUTATION.md#what-reached-the-socket)
at [09142570](https://github.com/davidfowl/wirelab/commit/09142570)
each failed the intended shared assertion in two runs.

At [09142570](https://github.com/davidfowl/wirelab/commit/09142570)
the integrated rerun passed all four build modes and all 3,908 portable
schedules. Later [deadline and upload checks](#what-the-socket-checks-add)
and [RFC checks](#upgrade-and-connect) ran separately.

[Three preliminary scale rounds](../../bench/scale/README.md#preliminary-c17-comparison)
measured C17 alongside one- and four-worker nginx, C# and Blood.
With 1,000 connections open, the original C process ended at about 140 MiB PSS
in all three trials. See the [fixed storage breakdown](../../docs/ARCHITECTURE.md#how-much-memory-does-a-c-connection-reserve).
Other jobs shared the host. Native Rattle is missing from those results.

At [f70ee87b](https://github.com/davidfowl/wirelab/commit/f70ee87b)
the integrated four-mode run passed after the admission callback change,
including the RFC and deadline cases. The subsequent
[quiet socket change](../../bench/scale/README.md#what-does-a-quiet-c-socket-retain)
cut median end PSS at 1,000 open sockets from 143,310 to 1,531.5 KiB.
At [7516801a](https://github.com/davidfowl/wirelab/commit/7516801a)
the [reset change](../../bench/scale/README.md#does-clearing-fewer-bytes-help)
kept the median at 1,589 KiB. Both comparisons saw lower median
throughput at four connections. All 3,908 portable schedules passed
on both builds. The [ownership test](test_quiet.c) passed in all four
build modes on both.

Open work includes the native gate, the integrated sanitizer rerun for
the updated listener, further [altered builds](../../evidence/MUTATION.md#additional-c17-socket-checks),
independent review and the full scale comparison. An ASan timing run saw a 331 ms
client pause exceed the 250 ms pressure threshold. Three isolated repeats
passed. Retain the miss when interpreting the repeats.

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
a nonzero exit status. The proof scripts require CBMC and Frama-C with Eva on PATH. If LeakSanitizer reports tracing, repeat on an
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
used Lean 4.19.0, GCC 14.2, CBMC 6.11.0 and Frama-C Manganese (Debian 20220511-manganese-3+b4) on Linux x86-64.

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
reader tests. The complete authority socket suite still needs the C listener.

### Buffered connection and socket checks

[connection.h](connection.h) separates input, output and transport teardown.
The transport keeps the cursor suffix while a response is outstanding.
After a short send it reports the exact count. The next request starts
only after the final write. A grant is a separate write before body input.
A handler can borrow decoded bytes through the current response. To retain
them across a later request it must copy them, as the
[ownership check](test_connection.c) does.

Storage starts at the smaller of 8 KiB and the reservation. It grows
geometrically up to the declared length or, for chunks, the configured
body limit (at most 16 MiB). Release follows the final write, even on close,
or `wl_dispose` on abort. During growth realloc may need both the previous and next
allocations. The data is contiguous, with valid length `size` and reserved
length `capacity`. No block padding is exposed. The request head, trailer
section and staged response each have their own 64 KiB budget.

Deadlines use monotonic milliseconds. The default head budget is 10 s.
The 30 s body budget earns a second per complete 64 KiB of decoded content
from the original start. A byte at the deadline earns no credit. A partial
write leaves its 30 s deadline unchanged. Date uses the UTC wall clock.
The test adapter shuts down output and discards input for at most 100 ms
as described in [teardown](../../spec/TEARDOWN.md).

The release, ASan, UBSan and TSan builds each passed 237 request-line,
51 chunked reuse, 9 binary fixed-length and 28 storage schedules from
the unchanged [portable runner](../../conformance/run.py). The driver
is [test_socket.c](test_socket.c) with the [echo handler](echo.c).
This tests framing and storage on one connection at a time. It cannot
establish isolation under concurrent load. The tests also step the clock
and acknowledge output one byte at a time, since a socket can coalesce
writes or accept the full response at once.

The runner uses `tools/netns.py` by default. If the host denies namespace
creation, use `WL_SHARED_LOOPBACK=1 src/c/check.sh` on an isolated host.
These two profiles select ephemeral ports. The local trial used this
fallback because the host denied unshare.

### What the proof establishes

[The harness](prove_scan.c) checks one arbitrary step of the actual section
scanner and one independent cursor read. The section starts with ordered
offsets bounded by 65,536, at most 100 fields and at most one request line.
The zero state meets those conditions. Each transition preserves them and
any new span lies within the written prefix. The cursor starts at or before
its end in an array of 65,536 bytes with a logical length no larger than
the array. It advances exactly once on a successful read and stays put on
exhaustion. The trial passed 219 properties. Using symbolic arrays avoids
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

[The field harness](prove_field.c) passed 131 properties. Given arbitrary
section counters, an index and a candidate span, a successful line cursor
stays within the section. Starting at any possible colon in that line,
the accepted name is nonempty and the value ends at the original end.
This checks the boundary arithmetic independently of token recognition.

[The whole-reader driver](prove_reader.c) gives Frama-C Eva a zeroed
request and body, plus a 65,536-byte input allocation. On each refill it
chooses arbitrary contents and a logical length from zero to 65,536. It
repeats until a head is complete or refused, then checks the body and
trailer access with arbitrary EOF observations. The header, target,
option, framing and body paths run together. The handover choice uses
the fixed strings `localhost:18094` and `fixture/1`. The exchange flags
and remaining quota vary independently.

Eva reported zero alarms and no warnings for this entry point. The proof
script checks the report because an analysis can return exit code zero
with unresolved alarms. The scanner and field CBMC checks distinguish
logical consumption from physical allocation bounds. The transport must
supply live readable fragments and the application must finish with each
borrowed span before that allocation changes.

These are source-level results. They assume the x86-64 data model,
Frama-C's libc specifications (including inet_pton), an exclusive owner,
valid C booleans and a compiler preserving C17 semantics. They do not
establish protocol correctness, termination, safety of different callers,
a compiled binary, or a listener. Recheck the driver if buffer sizes,
callback ownership or the selected handover strings change.

### When may the connection change hands?

[Decisions.lean](Decisions.lean) emits the reuse decision from
[Cycle.next](../../lean/Cycle.lean), proves the local gate satisfies
[ServerHandoff.Refines](../../lean/ServerHandoff.lean) and emits the
publication table. A protocol offer is matched by case-insensitive name
and exact version. CONNECT compares the target and Host with one local
authority. The reader makes no outbound connection.

[The exchange checks](test_exchange.c) exercise 512 combinations of body
completion, reply progress, switch authorization, closure and quota, then
repeat each with a failed body. A grant becomes a handover only after
the reply is written and flushed. A failed switch cannot resume HTTP.
These checks supply progress flags directly. A socket test still needs to
verify that the transport supplies those flags at the right time.

### What changed during the port

The shared Lean tables transferred directly. The server exception for
HTTP/1.0 and the single leading CRLF required separate handling. A check of
the version table alone would miss the exception. The existing
[framing cases](../../tests/library/framing_edges.py) clarified both
decisions, so the C tests check the caller as well. The older Frame model
cannot establish authority selection, request admission, chunk handling,
reuse or handover. Keep those obligations separate when recording results.

## Run the Linux listener

From the repository root with env.sh loaded, run `src/c/build.sh` and
`"$root/scratch/c-listener" 18094`. The example serves loopback.
Use [listener.h](listener.h) for an application. Supply a thread-safe
handler to `wl_settings`, pass the settings and an IPv4 address to
`wl_bind`, then call `wl_serve` once. The caller owns the listener until
`wl_destroy` after serve returns. The default is eight workers and
512 slots. A callback occupies a worker until it returns.

The [Room model](../../tla/Room.tla) supplied the ownership rules.
A seat stays charged from accept through teardown. One mutex orders
publication, event claims, retirement and reuse. Each one-shot arm gets
a new 48-bit turn above the 16-bit seat index. A stale event cannot
claim the next occupant. Turn exhaustion stops the listener.
The caller checks deadlines even if all workers are busy. At capacity
with a waiting client it checks the oldest idle socket after 250 ms
and peeks again before retiring it. One send or receive never waits for
readiness. A turn yields after 64 I/O iterations. The listener stages
a FIN and discards input for at most another 100 ms before retirement
(subject to scheduling and the 20 ms scan interval).

[Quiet connections](../../docs/ARCHITECTURE.md#how-much-memory-does-a-c-connection-reserve)
keep their slots and yield their request storage. Only the current worker
can detach a session. It checks for an empty cursor at the next head,
with no partial request, EOF or drain. A worker that wakes up without
input preserves the original deadline. Borrowed handler views expire
as before. Copy any request data needed after the response completes.

Run `python3 tla/check-room.py` for the model and its four controls.
Run `src/c/check.sh` for both socket adapters and the listener observations.
The model does not check the C binding. The shared framing cases caught
a valid semicolon in SignedHeaders that the Lean framing comparison
never exercised. The busy-client check exposed a timing problem with
separate head and body writes. TCP_NODELAY and MSG_MORE now let the
listener send them together. The Linux thread-count observation includes
one helper in the GCC TSan build. All four modes still require eight workers.

### Admission and waiting replies

The listener charges the declared length or full chunk allowance against
a shared 128 MiB default before granting Continue. A separate allowance
of the same size covers borrowed payloads awaiting socket writability.
Retire the oldest waiting replies first. A single payload too large to
park closes on backpressure. Applications must bound their own allocations.
Neither allowance includes fixed buffers, allocator overhead or kernel queues.

The optional per_address setting counts live TCP sockets under the same
lock that handles admission and retirement. Zero disables it. The example
accepts PORT [LIMIT]. Use `wl_bind6` for IPv6. It inherits Linux's
IPV6_V6ONLY setting. IPv4-mapped peers share the matching IPv4 key.
Other IPv6 peers share a key within each /64. The tests require IPv6
loopback for live admission and use synthetic keys for the mapped and
prefix boundaries.

The pressure profile passed before either shared byte allowance existed.
The [slow upload](../../tests/library/slow_bodies.py) check then timed out
waiting for the ninth chunked admission to fail. The [slow reply](../../tests/library/slow_replies.py)
check completed all 100 replies when only a bounded subset should fit.
[listener_checks.py](listener_checks.py) now runs both, plus slow heads
and concurrent address admission, in every build mode.

### What the socket checks add

The [deadline cases](../../tests/library/deadlines.py) passed in all four
build modes at [1d969715](https://github.com/davidfowl/wirelab/commit/1d969715).
Idle peers and unfinished second heads closed after 10.01–10.02 s.
The one-byte-per-second upload ended at 30.00–30.02 s. The server echoed
the full 80 KiB/s upload after 34.8 s. The latter earns time as it delivers
body bytes. These timings describe local loopback runs.

The first [metadata run](../../tests/library/chunk_metadata.py) stopped
in the test adapter. Its three-byte assertion belonged to the portable
upload fixture. The metadata case drains 128 bytes. The adapter now
selects that fixture explicitly and checks every byte. At
[4967f3ec](https://github.com/davidfowl/wirelab/commit/4967f3ec), all four
builds passed the original 48 schedules and the buffered and streaming
cases one byte below, at and one byte above 1 MiB of chunk framing.
The [trailer tests](../../tests/library/boundaries.py) also passed six
controls, 26 split writes and 25 incomplete prefixes in each build.

### Stop and write completion

Call `wl_stop` from another thread. The first call shuts down the listening
socket and starts one monotonic grace period (5 s by default). Admission
is checked after head validation and before reservation. An accepted body
keeps its own deadline. A response selected during grace advertises close.
A committed response can finish without dispatching its successor.
`wl_serve` returns 0 after draining, 1 after expiry and -1 on listener
failure. Workers are joined in all cases. A handler that ignores
`wl_cancelled` can delay joining indefinitely.

An optional atomic outcome lives until WL_WRITTEN or WL_INTERRUPTED.
It reports completion at the local socket, with no guarantee of delivery
to the remote application. The [shutdown adapter](test_shutdown.c) checks
the host result, each writer's outcome and a separate count of successor
calls. The [shutdown specification](../../spec/SHUTDOWN.md) explains why
observing only an EOF would miss a second dispatch.

### Streaming

Supply a producer in `wl_reply.stream` for a fixed length or use SIZE_MAX
for an unknown length. Each call can offer one block up to WL_BLOCK with
`wl_write`. The connection copies it before returning. It calls the producer
again only after writing that block. Empty writes do nothing. Success
without a block ends the stream. Failure or a length mismatch ends the
connection without a success marker. An optional X- trailer is emitted
only when the request nominates TE and offers trailers. HEAD skips production.

Setting `wl_settings.pull` selects a synchronous request handler after
validation and any Continue grant. Read into caller-owned storage with
`wl_read`. Zero confirms completion including trailer processing. A partial
return closes the connection. The handler's own allocations are outside
the listener's buffered admission budget. Unlike ordinary buffered I/O,
a synchronous handler waiting for a byte or a producer waiting on the
application holds a worker. Both must finish, observe cancellation, or
let their I/O deadline expire for shutdown to join them.

The shared socket tests exposed another scheduling assumption. With TSan
and a concurrent toolchain build a busy client took 133 ms between sends,
despite a 30 ms pause after receiving the response. The previous 100 ms
minimum retired it. C now waits 250 ms before pressure retirement. This
increases admission latency when all slots have just become idle.

### Upgrade and CONNECT

Configure a single local authority or protocol in `wl_config.selection`.
The optional `wl_config.admit` callback runs before body reservation and
Continue. Return `WL_ADMIT` to proceed, `WL_FORBID` for a 403 or
`WL_NOT_FOUND` for a 404. Both refusals close the connection.
Code using the earlier boolean callback must switch to these enum values.
The handler accepts by supplying a channel owner and status 101 for
Upgrade or 200 for CONNECT. A CONNECT here never dials another host.
The owner borrows a synchronous channel on the worker. Reads consume
the buffered suffix first. Socket operations spend the remaining write
deadline and shutdown grace. Returning ends the session.

A custom transport must handle WL_FLUSH by calling `wl_publish` with its
actual flush operation and the unconsumed cursor. A partial head, failed
flush or prior stop prevents publication. The in-memory adapter checks
both the fetch position and the committed byte count. The shared socket
checks split the last CRLF and send opaque bytes with the LF.

The [handoff checks](../../tests/streaming/handoff_checks.py) require a
4xx for an ineligible request. The original boolean hook always gave 403
and passed. The [RFC suite](../../tests/library/rfc9112.py) distinguishes
a forbidden CONNECT destination from a route with no matching Upgrade.
Four cases expected 404. At [2419650f](https://github.com/davidfowl/wirelab/commit/2419650f)
the demo made that distinction. All four modes passed 113 requests from
31 RFC sections, 13 switch cases, two handler refusals and the
[HTTP/1.0 stream cases](../../tests/library/legacy.py).

### Require C in the portable suite

`src/c/build.sh` writes the static library to `src/c/bin/libwirelab.a`.
Compile the application with `-std=c17 -pthread -Isrc/c` and link the
archive after its objects. The build links each adapter against that same
archive. Run the unmodified suite from the repository root.

```sh
src/c/suite.sh > "$root/scratch/c17-results.json"
```

The full project manifest requires client support from every entry.
The separate [C manifest](../../conformance/c17.json) requires all six
server profiles and the upload and handoff probes via --servers-only.
Without that option a missing adapter can silently appear as untested.
Client profiles stay outside this issue.

The published regressions went beyond the initial framing checks.
A transfer parameter containing a quoted comma needs tokenization before
classification. [The coding-chain cases](../../tests/framing/transfer_checks.py)
and [public records](../../tests/library/cve_public.py) now run in
`src/c/check.sh`. Repeat the structural proof after changing that tokenizer.

### Check the observers

Run `python3 evidence/check-c17.py` from the repository root. The
[altered builds](../../evidence/check-c17.py) compile in temporary
directories and must fail at the intended assertion after the original
passes. Twelve changes cover section, field and line limits, suffix
position, method and target status, one-letter field names,
transfer parameters, authority form, switch eligibility, publication and
reuse. Six more cover 505 text, exact budget fits, body storage, grants, earned
body time and the write deadline. A build error or a different assertion
is a failed check. These local controls do not establish coverage of all
transport schedules or all altered builds in the other languages.
