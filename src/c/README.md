# Starting the C server

[Issue 333](https://github.com/davidfowl/wirelab/issues/333) tracks the four stages.
The library runs on Linux with C17, libc, pthreads and epoll. It serves
HTTP/1.1 through a C handler. TLS and a client are outside this port.

## Build just what you need

Run these commands from the repository root. Each target builds the
[core server](core) with a C17 compiler and `ar`.

| Command | Output in `src/c/bin/` | Sources in addition to the core |
| --- | --- | --- |
| `src/c/build.sh core` | `libwirelab.a` | None |
| `src/c/build.sh app` | Library and `example` | [Loopback app](app/example.c) and [echo handler](handlers/echo.c) |
| `src/c/build.sh fixtures` | Library, `listener`, `shutdown`, `upload` and `handoff` | [Suite adapters](fixtures) and the echo handler |

For your own application, include [listener.h](core/listener.h), pass your
handler to `wl_settings` and link with `-Isrc/c/core -pthread src/c/bin/libwirelab.a`
after your source file. The library has no entry point or routes.

[Run the example](#run-the-linux-listener) or [run the portable suite](#require-c-in-the-portable-suite).
With no target, `src/c/build.sh` builds both sets of executables. The
[build test](tests/build.sh) builds each target in a fresh directory with
only the listed dependencies. The [socket checks](tests/listener_checks.py)
verify that only the fixture serves `/health`.

## Memory safety and release builds

**C17 still requires manual bounds and lifetime checks.** Treat the
[handler contract](core/connection.h) as part of the server interface.

* Keep reply buffers, field strings and callback contexts alive through
  the final write. A handler's local array expires when it returns.
* Copy request bytes before retaining them beyond the exchange. Duplex
  input has a shorter lifetime, just one callback.
* Keep shared application state safe for concurrent workers. Stop the
  listener and wait for `wl_serve` to return before destroying it.

The [release flags](core/release.sh) request libc fortification at level 3,
strong stack protection and stack clash protection. Coverage depends on
compiler, libc and target support. The [build test](tests/build.sh) uses
GNU `readelf` to require position-independent executables, a non-executable
stack and full RELRO with immediate binding for the example and all four
suite adapters. Applications linking the archive supply their own linker
flags. The [paired measurements](../../bench/scale/README.md#what-do-the-c-release-protections-cost)
could not resolve a consistent performance cost.

The [reader proofs](#what-the-proof-establishes) cover specific operations
and assumptions. They stop short of the threaded listener, application
callbacks and compiled binary. ASan, UBSan and TSan exercise separate
instrumented builds. Passing those runs cannot establish memory safety
for every input or thread schedule. Keep production deployment blocked
pending [independent review and release checks](../../docs/READINESS.md).

## Progress on issue 333

The [reader](https://github.com/davidfowl/wirelab/commit/0da1d448),
[buffered connection](https://github.com/davidfowl/wirelab/commit/29d11316)
and [epoll listener](https://github.com/davidfowl/wirelab/commit/7b13e476)
landed separately on main. The [fourth stage](https://github.com/davidfowl/wirelab/commit/5cda2f44)
adds shutdown, per-address
limits, protocol handoff and streaming. The table records the first
development checkpoints. Release approval requires the full gate.

| Stage | Branch checkpoint | Evidence |
| --- | --- | --- |
| Reader | [73ce1689](https://github.com/davidfowl/wirelab/commit/73ce1689) | CBMC and Eva checks, 256 Lean frame reports, 48 chunk prefixes and nine altered builds. |
| Connection | [e9ceb0f2](https://github.com/davidfowl/wirelab/commit/e9ceb0f2) | The serial adapter passed 297 server and 28 storage schedules in release and each sanitizer mode. |
| Listener | [1ad28a97](https://github.com/davidfowl/wirelab/commit/1ad28a97) | The epoll adapter passed the same schedules, pressure and socket checks in all four modes. |
| Lifecycle | [acafedef](https://github.com/davidfowl/wirelab/commit/acafedef) | The release adapters passed all six portable server profiles plus request body and handoff probes. |

### What did the shared scenarios add?

The C sources in [efea8610](https://github.com/davidfowl/wirelab/commit/efea8610)
passed `src/c/check.sh --vigil`, `src/c/suite.sh` and
`python3 evidence/check-c17.py` on Linux with GCC 14.2 and shared
loopback. In each of the four modes, Vigil judged the 112 framing cuts,
four reuse schedules, one shutdown trial and their controls. The framing
host also matched 12 body length vectors and detected all 12 changed
expectations. The portable suite passed all 3,908 schedules.

Two gaps came from the test setup. The shared hosts could use different
flags or an old archive, so the original sanitizer runs missed the empty
body case in the framing host. The [updated fixture](https://github.com/davidfowl/wirelab/commit/866c78f4)
passed UBSan with the same inputs. Also, registering C as a consumer made
the shared quota check expect 1,000 requests. The [C adapter](https://github.com/davidfowl/wirelab/commit/96d0c4e7)
now passes 100 explicitly. Neither correction changed the server.

### Earlier checks by revision

We repeated the first three stages in separate checkouts after bringing
in main at [e3377cbf](https://github.com/davidfowl/wirelab/commit/e3377cbf).
The [reader](https://github.com/davidfowl/wirelab/commit/4cb08a95),
[connection](https://github.com/davidfowl/wirelab/commit/da79cd75)
and [listener](https://github.com/davidfowl/wirelab/commit/c405d79b)
each passed their own `src/c/check.sh`, `src/c/prove.sh` and
`python3 evidence/check-c17.py`. These were local repeats by the same
builder. Independent reproduction is open.

The next repeat used main at [c49d9c92](https://github.com/davidfowl/wirelab/commit/c49d9c92).
The [reader](https://github.com/davidfowl/wirelab/commit/56ef6f0b),
[connection](https://github.com/davidfowl/wirelab/commit/8103b1c0) and
[listener](https://github.com/davidfowl/wirelab/commit/6e80e937) passed
those checks and the 93 conformance runner tests. The reader run also
passed the 44 tests in the other changed Python test modules. Invoke
`python conformance/test_runner.py` separately because it imports its
companion modules from its script directory.

### Current evidence

[45d18822](https://github.com/davidfowl/wirelab/commit/45d18822), with
main through [2164d601](https://github.com/davidfowl/wirelab/commit/2164d601),
passed the complete C run on Linux x86-64. This includes the staged
short-stream shutdown, standalone consumer, Early Hints, alternating
duplex and stored-reply replacement changes.

| Check | Result |
| --- | --- |
| `src/c/preflight.sh` and `src/c/prove.sh` | Three CBMC harnesses passed. Eva reported zero alarms under the stated reader assumptions. |
| `src/c/check.sh` | Release, ASan, UBSan and TSan passed. Each included 27 duplex observations, 16 replies through three replacements, and 130 requests for 11 public records. |
| `src/c/suite.sh` | 374 server schedules, 48 request body and 3,486 handoff schedules passed. |
| `python3 evidence/check-c17.py` and the socket controls in `check.sh` | 21 direct and 13 socket changes with four overlaps. All [30 distinct changes](../../evidence/MUTATION.md#c17-quoted-commas-and-target-decisions) were detected. |
| `python -m unittest bench.scale.test_c17` | Five tests passed, including replay of nine archives. The [two event loop experiments](../../bench/scale/README.md#should-a-single-worker-collect-more-ready-sockets) did not justify a listener change. |

The [reader](https://github.com/davidfowl/wirelab/commit/ef13c7aa),
[connection](https://github.com/davidfowl/wirelab/commit/c0314bc1)
and [listener](https://github.com/davidfowl/wirelab/commit/fcb48dd9)
checkpoints passed their respective proof, sanitizer and altered-build
checks on the same main revision. Each also passed 93 runner tests.
The reader checkout passed 72 tests in the changed Python modules and
replayed the mixed-clock pressure and Rattle handover observations.
The handover replay reads saved observations. A live run still needs
the native compiler.

The [scale run at 63c49838](../../bench/scale/README.md#all-servers-at-63c49838-with-c17)
now includes native Rattle and C17. For warm 3-byte replies, C17 served
62,025 requests/s against 67,411 for one nginx worker and used 26.9 µs
of CPU per request against 12.2 µs. For 1 MiB replies C17 served 7,283
requests/s against 3,288 and used 182.7 µs against 299.2 µs. Rattle
served 7,373 requests/s in that row. Compare only within that run.
It predates the [quota changes](https://github.com/davidfowl/wirelab/issues/350).

In the [later five rounds at 33f09d0b](../../bench/scale/README.md#all-servers-at-33f09d0b-with-replies-in-pieces),
C17 still closed after 100 requests. At 1,000 open connections the
medians were 60,841 requests/s for C17 and 59,322 for one nginx process.
The lead changed hands. CPU per request was 28.2 µs against 14.2 µs.
At 1 MiB C17 served 7,752 requests/s against 3,231 and used 165.9 µs
against 303.7 µs. These short loopback runs do not measure sustained load.

Both comparisons predate the [change to who waits in epoll](#who-waits-in-epoll).
In a [five-round repeat with longer warmups](../../bench/scale/README.md#does-the-result-survive-longer-warmups),
eight C workers and one nginx worker each shared three CPUs with the
load generator. The medians were

| Workload | C GET/s | nginx GET/s | C CPU µs/GET | nginx CPU µs/GET |
| --- | ---: | ---: | ---: | ---: |
| 3 B | 94,490 | 58,598 | 7.56 | 14.16 |
| 1,000 open | 72,263 | 60,106 | 8.65 | 15.05 |
| 64 KiB | 42,364 | 51,755 | 17.38 | 15.05 |
| 1 MiB | 8,476 | 2,757 | 129.25 | 353.55 |

At 64 KiB nginx led on both measures in four rounds and had lower
median p99 latency (285 µs against 451 µs). Compare the two servers
within this trial. The older all-server runs used different conditions.

The complete native repository gate, remaining altered builds and
independent reproduction are still open.

At [b7500c12](https://github.com/davidfowl/wirelab/commit/b7500c12),
the portable server suite passed all 3,908 schedules again. The updated
shared idle-slot checks passed in all four builds. A clean archive of
`src/c` built the standalone example. A GET, a binary echo and another
GET each returned 200 over the same TCP connection.

Two earlier runs saw EOF in the eight-slot busy check. At `8c788b3a`
the full ASan adapter failed on follow-up 12. At `162d2de6` the
listener-stage release adapter failed on follow-up 15. Each passed
three isolated repeats. We separated the compiler and test CPU sets
for the later socket runs. All runs kept the same 250 ms idle threshold.
The timing observations alone cannot identify when the server began
waiting or establish the cause of the early closes.

The same busy-client check later saw EOF under ASan on both sides of
the directory split. At `33cb8683` the observer measured 241 ms from reply
to send and 430 ms between sends. At `c1fe2e02` it measured 200 ms and
303 ms respectively. Neither run reported an ASan error. Three isolated
repeats on the first checkout passed with maximum pauses of 34, 69 and
36 ms. A further repeat on `c1fe2e02` sharing CPUs with the compiler
saw EOF with 366 ms between sends. Three repeats on a separate CPU
passed with maximum pauses of 33, 178 and 83 ms. The different timings
leave the cause open.

The [hardened release](https://github.com/davidfowl/wirelab/commit/ff3c7244)
passed all 3,908 portable server schedules. GCC 14 and Clang 19 each
built all three targets independently and passed the ELF checks. Release,
ASan and UBSan completed their socket runs on dedicated CPUs.

In the first TSan run, writer 3 delivered 9,977,774 of 16,777,216 bytes
during `shutdown.mixed.expire`. The observer resumed 972.6 ms into
the 1,000 ms grace period. A repeat passed that case but the observer
resumed 10.6 ms late in `shutdown.olderTrailers.expire`, making that
measurement inconclusive. A third run passed all 24 shutdown schedules
with unchanged deadlines. No TSan race report accompanied either miss.

### When did the idle clock start?

The [busy-client check](../../tests/library/idle_slots.py) requests 30 ms
between replies and follow-ups. The listener measures from its own write.
A client can spend part of that interval waiting to run and read the
reply. The [timing probe](tests/idle_timing.py) builds a temporary copy of
the listener. It records the idle timestamp, the time of the sweep that
found the receive queue empty and a sample immediately after retirement.
It joins the peer port to the client's next attempt on the same Linux
monotonic clock. The release library has no tracing. Clean builds of
`14b514d9` and `75ada16b` with GCC 14 produced byte-for-byte identical
copies of the archive and each of the five release executables. This comparison
isolates the timing probe. Both revisions already enabled hardening.

Two ordinary ASan runs under CPU contention saw EOF. The last column
is a lower bound because the server samples after it closes the socket.
The idle clock counts whole milliseconds.

| Follow-up | Client reply to next attempt | Idle ticks at client reply | Idle ticks at sweep | Close preceded attempt by at least |
| --- | ---: | ---: | ---: | ---: |
| 19 | 60.79 ms | Unrecorded | 270 | 16.85 ms |
| 39 | 128.87 ms | 141 | 264 | 4.70 ms |

In both observations the server retired the connection after the 250 ms
minimum and before the next attempted send. They remain failed busy-client
runs. They cannot explain earlier closes without matching server times.
A send before the post-close sample alone cannot establish ordering.

Run from the repository root. The first command pauses each client once
for 600 ms, then repeats with the first byte of the next GET already sent.
The second keeps the ordinary schedule and propagates any failure.

```sh
python tools/netns.py python -m src.c.tests.idle_timing
python tools/netns.py python -m src.c.tests.idle_timing --ordinary
```

On this host the network namespace was unavailable, so we ran on shared
loopback with temporary ports. With `--sanitize address`, `undefined`
and `thread` the forced pauses led to retirement after 264, 268 and 263
ticks respectively. All eight clients finished each split GET run.
The [direct test](tests/test_quiet.c) supplies an explicit sweep clock.
It keeps the slot at 249 ms, keeps it at 250 ms without pressure or
with a queued byte, and retires the quiet connection under pressure at 250 ms.
It passed three times in release and each sanitizer mode.

### Earlier runs and what changed

At [7516801a](https://github.com/davidfowl/wirelab/commit/7516801a),
the updated listener passed the following checks on Linux x86-64.

| Command | Observed result |
| --- | --- |
| `src/c/suite.sh` | 3,908 schedules across six server profiles (374), streamed requests (48) and handoff (3,486). Client profiles are outside the port. |
| `src/c/check.sh` | Release, ASan, UBSan and TSan passed, including the [quiet socket test](tests/test_quiet.c), [deadlines and uploads](#what-the-socket-checks-add), [RFC cases](#upgrade-and-connect), 130 requests for 11 public records and 699 coding chains. |
| `src/c/prove.sh` | Three CBMC harnesses passed. Frama-C Eva reported zero alarms under the [reader assumptions](#what-the-proof-establishes). |
| `python3 evidence/check-c17.py` and the socket controls in `check.sh` | 18 direct changes and nine altered listeners at that revision. Later checks below extend the list. |

The [first scale run](../../bench/scale/README.md#preliminary-c17-comparison)
exposed the cost of keeping a session on every socket. In
[alternating rounds](../../bench/scale/README.md#what-does-a-quiet-c-socket-retain)
at 1,000 open sockets, releasing idle storage cut median end PSS from
143,310 to 1,531.5 KiB. At four sockets the worker caches cost more.
The [reset comparison](../../bench/scale/README.md#does-clearing-fewer-bytes-help)
also saw lower median throughput with four sockets.

[Three new rounds](../../bench/scale/README.md#compare-the-redesigned-c-listener)
compared the updated C binary with nginx, C# and Blood. At 1,000 sockets
with four senders C ended at 1,588 KiB. With 64 KiB replies C used about
twice the CPU per GET of one-process nginx. The shared host limits timing
conclusions. An earlier ASan pressure run also saw a 331 ms client pause
exceed the 250 ms threshold. Three isolated repeats passed.

After merging main through `c49d9c92`, [5c5836ac](https://github.com/davidfowl/wirelab/commit/5c5836ac)
passed the 3,908 portable server schedules again. The [hint](#sending-early-hints)
and [capacity](#checking-the-default-listener) checks below are additional.
[Changing the worker count](../../bench/scale/README.md#how-many-workers-help-with-four-senders)
also changed the comparison with nginx, even with the same C binary.

The [hint revision](https://github.com/davidfowl/wirelab/commit/9228eb59)
passed the full C checks. After adding the separate consumer and
default-capacity checks, the [next run](https://github.com/davidfowl/wirelab/commit/fc1a950d)
passed release, ASan and UBSan. The TSan build saw EOF on follow-up 12
during the eight-slot busy test. The client measured 55 ms from the
prior reply to the next send, 51 ms from that send to failure and
471 ms from the previous send to failure. These observations do not
establish when the listener began waiting. Three isolated TSan repeats
passed without changing the 250 ms retirement threshold or the test.
Each repeat finished with no additional descriptors.

The [full repeat](https://github.com/davidfowl/wirelab/commit/cfc0470b)
used the same source tree as `fc1a950d`. All four modes passed, including
the TSan busy test with a longest client pause of 151 ms. The three CBMC
harnesses passed and Eva reported zero alarms under the stated assumptions.
The portable suite passed 3,908 schedules. All 26 distinct altered builds
were detected. To repeat from the repository root, load `env.sh` and run
`src/c/preflight.sh`, `src/c/prove.sh`, `src/c/check.sh`, `src/c/suite.sh`
and `python3 evidence/check-c17.py` in that order.

The full `bash verify.sh compat` run passed at
[e9cdc8f3](https://github.com/davidfowl/wirelab/commit/e9cdc8f3), before
the hint and standalone consumer changes. That run used rustc for Rattle.

The [duplex revision](https://github.com/davidfowl/wirelab/commit/bffa8690)
passed the complete C run including 27 duplex checks per build. A separate
compatibility run on [fdbe0247](https://github.com/davidfowl/wirelab/commit/fdbe0247)
observed a reset in `stream.tail-short`. Three isolated repeats passed.
The [direct check](tests/test_connection.c) then showed a deterministic difference.
When a producer stopped short after a successful send, the connection
requested immediate disposal instead of staged shutdown. No packet trace
establishes the exact cause of the reset.

[9e25f8b9](https://github.com/davidfowl/wirelab/commit/9e25f8b9) reports
an interrupted outcome and requests staged shutdown, with no terminal
chunk or dispatch of the next request. The direct test passed in all
four builds. Three repeats of all 11 stream schedules per build passed.
A new [control](../../evidence/MUTATION.md#c17-short-stream) checks the
shutdown decision independently of loopback timing. The complete
`bash verify.sh compat` repeat at `9e25f8b9` passed with rustc.

### What the C checks missed after merging main

Two dependencies outside the C build changed. Both failures occurred
in checks run by `verify.sh` outside the `python -u -m tests.*` lines.
When updating a shared API, include the checks that compile temporary
fixtures and inspect generated code.

* At [b27a7598](https://github.com/davidfowl/wirelab/commit/b27a7598),
  `python -u evidence/check-head-timeline.py` could no longer compile
  the Rattle first-byte fixture. [66c3626f](https://github.com/davidfowl/wirelab/commit/66c3626f)
  supplies ordinary listener mode after #276. All 12 read schedules,
  four waiting checks and nine controls passed with the same assertions.
* At [87a7846e](https://github.com/davidfowl/wirelab/commit/87a7846e),
  `python -u evidence/check-outbound.py` expected four Blood response
  encoders. Clean builds on either side of [49b3b950](https://github.com/davidfowl/wirelab/commit/49b3b950)
  showed why changing the count alone failed. Eight wrappers now delegate
  to four encoders. [9b63a877](https://github.com/davidfowl/wirelab/commit/9b63a877)
  requires two wrappers per encoder and checks each emitted copy.
  The four switch encoders remain separate. The outbound proof run
  passed, including 17 expected Lean rejections.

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

To repeat the C part of the gate with the shared Vigil models, run

```sh
scripts/ci/vigil.sh
src/c/check.sh --vigil
```

In each mode the framing, reuse and shutdown hosts link the same temporary
archive as the socket tests. Vigil judges the observed traces and their
controls. The framing host also runs the generated body length vectors.
These checks cover the sampled schedules. They add no instrumentation to
the shipped library. Plain `src/c/check.sh` skips these shared scenarios.
For a standalone release host, [build-host.sh](build-host.sh) rebuilds
the archive from source so a previous fixture build cannot affect the run.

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
git diff --exit-code -- src/c/core/policy.h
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
reader tests. The [listener checks](tests/listener_checks.py) also run the
[shared authority suite](../../tests/library/targets.py) over TCP.

### Buffered connection and socket checks

[connection.h](core/connection.h) separates input, output and transport teardown.
The transport keeps the cursor suffix while a response is outstanding.
After a short send it reports the exact count. The next request starts
only after the final write. A grant is a separate write before body input.
A handler can borrow decoded bytes through the current response. To retain
them across a later request it must copy them, as the
[ownership check](tests/test_connection.c) does.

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

nginx [caches the HTTP date](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_times.c#L103-L126)
and [copies it into the header](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L475-L480).
C17 keeps [one stamp per thread](core/http_date.h), so workers share no mutable
date buffer. Each response samples the clock and copies the text into its
own head. Any change of second refreshes the stamp, even a backwards step.
The upstream [proxy header test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/proxy_merge_headers.t#L115-L118)
covers Date forwarding only. We reviewed it without running it.
[Connection tests](tests/test_connection.c) cover reuse, midnight, clock reversal
and a failed time sample.

The test adapter shuts down output and discards input for at most 100 ms
as described in [teardown](../../spec/TEARDOWN.md).

The release, ASan, UBSan and TSan builds each passed 237 request-line,
51 chunked reuse, 9 binary fixed-length and 28 storage schedules from
the unchanged [portable runner](../../conformance/run.py). The driver
is [test_socket.c](fixtures/test_socket.c) with the [echo handler](handlers/echo.c).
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

[The exchange checks](tests/test_exchange.c) exercise 512 combinations of body
completion, reply progress, switch authorization, closure and quota, then
repeat each with a failed body. A grant becomes a handover only after
the reply is written and flushed. A failed switch cannot resume HTTP.
These checks supply progress flags directly. The [handoff checks](../../tests/streaming/handoff_checks.py)
exercise the listener over TCP.

### What changed during the port

The shared Lean tables transferred directly. The server exception for
HTTP/1.0 and the single leading CRLF required separate handling. A check of
the version table alone would miss the exception. The existing
[framing cases](../../tests/library/framing_edges.py) clarified both
decisions, so the C tests check the caller as well. The older Frame model
cannot establish authority selection, request admission, chunk handling,
reuse or handover. Keep those obligations separate when recording results.

## Run the Linux listener

From the repository root with env.sh loaded, run `src/c/build.sh app` and
`src/c/bin/example 18094`. The [standalone loopback example](app/example.c)
links the [echo handler](handlers/echo.c) and `bin/libwirelab.a`. The separate
`bin/listener` test adapter includes the benchmark and fixture routes.
The [consumer check](tests/listener_checks.py) scans the example for fixture
markers and requires the scanner to recognize the companion adapter.
It runs the same 48 [Continue and reuse schedules](../../conformance/continue_pipeline.py)
against each. After the echo, only the fixture serves `/health`.
The shared consumer test now exercises the standalone binary.
Use [listener.h](core/listener.h) for an application. Supply a thread-safe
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

### Who waits in epoll?

Usually one worker waits, takes one event, serves it and goes straight
back to the shared epoll set. The others wait on a condition variable.
The accept thread checks at 1 ms intervals while requests are active.
If nobody is watching and a turn started in an earlier tick, it signals
a spare. It checks again even if the signal reached nobody. When all
workers are busy, a worker returning from its callback can take the next
event itself. A signal never transfers a socket or reserves a worker.

After 4 ms of quiet with a watcher, the accept thread returns to its
20 ms sweep interval. The next worker wakes it through the existing
eventfd before entering a handler. The sleep decision and wake flag share
the seat lock. A fixed reply with at least 256 KiB pending opens a 20 ms
window for all workers to wait in epoll. More large writes renew it.
The accept thread ends the window on its first check after expiry.
Workers already in epoll can finish their waits. Stop wakes sleeping
workers before joining them. No phase deadline or buffer limit changes.

The [Vigil model](../../vigil/models/c17_watch.vigil) checks one queued
event, a blocked worker and a spare under an ideal scheduler. Its 2 ms
bound does not cover OS scheduling. The [socket test](tests/watch.py)
opens eight connections, holds seven handlers and requires an answer on
the eighth before releasing them. See the [three scheduling trials](../../bench/scale/README.md#can-eight-c-workers-handle-small-replies-like-one)
for the costs of keeping a single worker active on large transfers.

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
[listener_checks.py](tests/listener_checks.py) now runs both, plus slow heads
and concurrent address admission, in every build mode.

The [replacement case](../../tests/library/slow_replies.py) added on
main also needs a writable store. The immutable benchmark adapter
could only initialize a key. The separate `--replies` mode now reserves
three 6 MiB versions for each of two keys (36 MiB of application storage
plus metadata). The slow-reader and shared-update fixtures use the
two keys under different names, each in its own process. No storage for
these versions is allocated in the scale run.

The handler reserves a free version under the lock, copies the PUT data
outside it and publishes under the lock. Each GET borrows the current
version with a separate atomic write outcome. A version may be overwritten
only after every such outcome has left WL_PENDING and another version is
current. If all versions are occupied, a PUT gets 503. In all four builds
16 stalled replies retained their original bytes through three replacements.
The [shared update test](../../tests/library/isolation.py) also passed with
a different upload paused on another socket.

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
to the remote application. The [shutdown adapter](fixtures/test_shutdown.c) checks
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

`src/c/build.sh core` writes the static library to `src/c/bin/libwirelab.a`.
Compile the application with `-std=c17 -pthread -Isrc/c/core` and link the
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
body time and the write deadline. Two more cover the clock after a 103
and the limit on suppressed HTTP/1.0 hints. A build error or a different assertion
is a failed check. These local controls do not establish coverage of all
transport schedules or all altered builds in the other languages.

### Sending Early Hints

Return a 103 with one to 100 Link fields, a `next` callback and optional
`next_context`. Keep that context alive until the callback returns or the
connection is disposed. The one-based index counts proposed hints. A
callback can propose another hint or return a final reply. Finish reading
any upload before the first proposal. CONNECT and switching after a hint
are excluded. A 204 uses an empty reason phrase, as in the shared observer.

The listener stages the whole section before writing. A custom driver
must handle `WL_FLUSH` by calling `wl_publish` with a flush operation.
On `WL_AGAIN`, sample monotonic time and call `wl_drive` again before
sending anything. Hints, continuations and final output share the original
write deadline. HTTP/1.0 skips hint output but runs each continuation.
Each proposal spends one of `max_interim` slots (1–16, default 16).
A 100 spends one too. Invalid proposals and exhaustion give a closing
500 at a clean boundary. A failed write or flush ends the exchange.

The [direct test](tests/test_connection.c) controls partial writes, a failed
flush, deadline equality and the next request. See the
[protocol rules](../../spec/EARLY-HINTS.md).

The unchanged [426 suite](../../tests/library/upgrade_required.py) passed
in release, ASan, UBSan and TSan. It checked 84 replies naming the
configured protocol and 84 refusals without one, plus handler field
ownership and the 100-field limit. The streaming adapter hands the
`/duplex` upload to the record callback. This route exercises a 426
with an empty upload. The nonempty exchanges below test progress.

The [controlled loopback host](fixtures/test_hints.c) passed the unchanged
[Early Hints observer](../../tests/library/early_hints.py) and
[failure schedules](../../tests/server/hints/run.py) in all four builds.
The observer waits for each 103 before it releases the callback. The host
counts completed output boundaries and injects one failed hint flush.
It uses the connection driver directly. The 426 cases above exercise
the epoll listener with a 103 before the final reply.

### Checking the default listener

The [socket runner](tests/listener_checks.py) also calls the unchanged
[isolation](../../tests/library/isolation.py),
[admission](../../tests/library/admission.py) and
[teardown](../../tests/library/teardown.py) observers. Release, ASan,
UBSan and TSan passed three probes each behind 1, 4 and 511 idle peers.
At 512 uploads, one release let the waiting request finish. With all
512 peers idle, a new client could enter without evicting the newest.
The eight-slot test alone could not check the default.

With four bytes of request budget, 32 pairs of overlapping uploads each
admitted one request. A paused response held its reservation. Teardown
returned one reply and EOF with up to 1 MiB queued, and ended the wait
for a peer that kept writing.


At [9228eb59](https://github.com/davidfowl/wirelab/commit/9228eb59) the two
hint controls brought the direct count to 20. The [extra-slot
control](../../evidence/MUTATION.md#c17-listener-capacity) adds a tenth
altered listener. Four changes run through both paths, giving 26 distinct
changes at that point. The short-stream control brings this to 27.
The shared list still has gaps.

### Replying during an upload

A pull handler can set `stream.duplex` and `stream.length = SIZE_MAX`
to transfer the remaining upload to the connection. It can also read an
initial prefix synchronously with `wl_read`. The transfer fixes the earlier
of the existing body deadline, including any time already earned, and the
new write deadline. Later records earn no time.

After flushing the response head, the driver calls the callback with
`WL_OPEN_RECORD`, then `WL_DATA_RECORD` for each borrowed input block,
then `WL_END_RECORD` after the complete request including trailers. Blocks
need not match HTTP chunk boundaries. Each call can write one block with
`wl_write` or return true without writing. A false return ends the exchange.
Keep the callback context valid through completion. The input and writer
are valid only during the call. With the listener, a wait for input or
writable space goes back to epoll. Calls alternate on a connection.
There are no concurrent callbacks on one upload.

The driver checks the clock again after every callback. It requires
`wl_publish` on each `WL_FLUSH`, including the last chunk, before moving
on. Only a successful end callback permits the terminator. HTTP/1.0
uses the close to delimit the content. See the [duplex rules](../../spec/DUPLEX-RESPONSE.md).

The [one-worker host](fixtures/test_duplex.c) runs 24 unchanged TCP cases from the
[shared suite](../../tests/library/duplex.py) and its additional 205, 304
and CONNECT refusals. A second connection finishes while the first waits
for its next byte. Other cases hold back the final trailer byte, transfer
after an initial handler read, check time earned before transfer and
hold back response reads. The [direct check](tests/test_connection.c) also
refuses failed flushes after data and after the terminal chunk.

The [C runner](tests/duplex_checks.py) excludes the two successful early-return
cases because the connection owns reads through END. A callback can fail
but cannot signal successful completion with unread input. It also excludes
the other servers' six-way outcome reports. C currently distinguishes local
write completion from interruption. The hosted parallel I/O tests do not
describe this alternating callback API.

The shared stop and expiry cases use the same single worker. The host
requires the stop response to finish in both runs. With time left,
the upload must finish and the queued successor must stay unserved.
When grace expires, the host requires an interrupted upload and a
nonzero drain result. The client separately checks the final bytes.
