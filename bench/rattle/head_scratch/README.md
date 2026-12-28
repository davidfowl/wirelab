# Can a Rattle worker reuse an output vector?

[RFC 9112 §2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the ordered response bytes. [Section 9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires response order on a pipeline. Preserve status, Date, fields,
framing and body across partial writes and across worker visits.

Local rule for this disposable experiment on 69f3158d. Each ordinary
worker starts with an empty output vector. It may reclaim a vector
only after delivery succeeds. Clear the length first and retain at
most 512 bytes of capacity. A parked reply owns its complete envelope
and offset until another worker resumes delivery. Keep all existing
timeouts, accounting, field and section limits. Do not change the
store workload or the Date sampling rule.

## What the worker keeps

[The patch](scratch.patch) gives each ordinary `Server::listen`
worker an initially empty `Cell<Vec<u8>>`. An idle worker that has
never built a response allocates no buffer. A temporary `Slot` can
borrow the cell. `Response::envelope` takes the vector and writes the
status, a fresh IMF-fixdate and fields into it. The
[Date rule](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
and calendar arithmetic are unchanged. There is no cache of the
previous second. The field count and size checks still run before
the first write. The existing 64 KiB section limit applies even if
the vector grows larger while assembling the response.

The worker cannot lend out that vector while a reply owns it.

1. `Output::deliver` writes from the current offset in the head,
   payload and end. A partial send can move the whole `Reply` into
   `room::Stage::Reply`, with its original offset and write budget.
   The connection can then wait for EPOLLOUT without the worker.
2. A worker resuming that reply uses its existing envelope. Neither
   a fresh head nor a second Date is needed. `Reply::complete`
   consumes the reply only on the two successful delivery paths,
   after flush. A failed send drops its envelope.
3. The completing worker can keep one cleared vector. If that
   worker already holds an unrelated spare, a small completion
   replaces it and an oversized one leaves it alone. A producer
   stream, duplex response or standalone transport takes no worker
   storage. The ordinary envelope still uses direct formatting there.

At eight workers the spare capacities sum to at most 4,096 bytes.
Active and parked envelopes, vector metadata and allocator overhead
are additional. This bounds retention between completed sends. It
does not cap temporary allocation, the kernel queue, or process memory.
The separate request head still follows `slot.recycle(whole)`. Both
`Slot::freed` and the first-release timestamp in `Room::let_go`
from #257 remain in place.

## Native observations

The [two captures](wire.jsonl) checked exactly 9 and 12 replies over
two serial connections per build. The fixed cases include a two-GET
pipeline, a HEAD, duplicate Link fields, a chunked reply with
trailers, and explicit close with EOF. Each response must match
the complete expected bytes with Date drawn from the client interval
on the same machine. No throughput input or rate measurement is
part of this fixture.

The [diagnostic patch](marks.patch) adds two routes, a scripted short
write and stderr events. The unmarked build keeps the store unchanged.

| Observation on the one-worker diagnostic | Result |
|---|---|
| First 404, then a reply with two Link fields | Cleared capacities 144 and 288 bytes |
| First take on a new connection | 288 bytes available, length zero |
| A 1,024-byte field | 2,176-byte capacity discarded, next take starts at zero |
| First write limited to 13 bytes on the 202 reply | Parked 13 of 73 head bytes, resumed at 13, then saved 144 bytes |

The scripted write uses a real socket. The ordinary progress and
timeout checks decide whether to park. The worker is alone and the
short write leaves output. No event reports a save between park and
resume. [Replay controls](test_scratch.py) insert an early save,
remove a resume, reset its offset, retain an oversized vector, alter
a returned length, lose capacity, and disturb order, bytes, identity
or EOF. The marks check capacity continuity. A different allocation
of identical capacity could pass. A single worker cannot demonstrate
migration to another worker.

The first native proof attempt exhausted temporary space, and the
following diagnostic export failed for the same reason. Both passed
from fresh exports after freeing scratch space. [The first fixture](first.jsonl)
failed EOF because its reader omitted the existing `X-Note: start`
field and expected the wrong trailer value. The corrected fixture
requires that field and `X-Note: end` per the
[unchanged store](../../../src/rattle/examples/store.rs). Both native
hashes stayed the same. The test suite preserves that failed capture.

On 0f36c216 `root` checked both executable and verdict pairs,
replayed the stored capture and 12 tests, rechecked Lean and TLC
including the three counterexamples, and ran the fixture again
under the shared lock. The same two native binaries produced 9
and 12 checked responses with 26 diagnostic marks. This was an
independent run with supplied binaries.

`root` independently verified the ordinary publication against its
verdict before and after running
[`slow_replies.replaced`](../../../tests/library/slow_replies.py)
on CPUs 0 and 1. With eight workers and 512 connections, PUT of
`LARGE` and `SMALL` returned 201. Sixteen stalled replies kept
their original content through three replacements. During that call
the server used 822.828 ms process CPU and the client 760.787 ms.
Server VmHWM reached 20,388 KiB. This is one correctness observation.
It has no matched baseline and does not isolate allocation or prove
a performance improvement.

## Proof and model limits

- [Lean](Head.lean) proves retention at and above the boundary, the
  sum bound for individually bounded spares and reconstruction from
  an acknowledged prefix and the remaining suffix. It assumes the
  implementation preserves the byte sequence and exact offset.
- [TLC](Head.tla) explores seven distinct states with two possible
  workers, one small allocation, an optional park at byte 13 and
  resumption by either worker. Premature return, lost progress or
  duplicating a spare breaks the invariant. No scheduler fairness
  or time bound is assumed or proved.
- [Vigil](../../../spec/vigil/rattle_head_scratch.vigil) checks
  four one-reply scenarios including capacities 512 and 513 and
  five expected failures. The checker models the 13-byte partial
  write. These are model checks only. The independent Python replay
  checks the native marks without a `vigil judge` connection.

## Reproduce

Use separate clean exports and a pinned Rattle toolchain. From the
repo root, put each published store in `$BIN` under its arm name,
with its corresponding `.verdict` file beside it.

```bash
b=bench/rattle/head_scratch
m=bench.rattle.head_scratch
for arm in scratch marks; do
  work="$BUILD/$arm"
  mkdir "$work"
  git archive 69f3158d src/rattle | tar -xC "$work"
  patch --fuzz=0 -p1 -d "$work" < "$b/scratch.patch"
  if [ "$arm" = marks ]; then
    patch --fuzz=0 -p1 -d "$work" < "$b/marks.patch"
  fi
  (cd "$work/src/rattle" && bazel build --lockfile_mode=error :store)
done
python tools/netns.py taskset -c 0-3 python -B -m "$m.check" capture.jsonl --capture "$BIN"
```

The recorded builds replayed audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Native actions rechecked the
library through typing and the store through verdict and publish
using checked dependencies. The [fixture](check.py) pins both SHA-256
values and compares each binary to its verdict before and after.
The host denied network namespaces, so the runs used exclusive
loopback access with ephemeral ports. Builds and socket checks shared
one lock. This experiment makes no changes to the server sources on
the shipping branch. It did not run the full release matrix.

Offline replay uses the pinned TLC jar in `TLC_JAR`, Lean and Blood.
The Rust compatibility checks exercise fixed-width dates and the
22 in-memory representation checks, including seven-byte writes.
Those compatibility checks never enter the native worker loop.

```bash
python -B -m "$m.check" "$b/wire.jsonl"
python -B -m unittest "$m.test_scratch"
RUSTUP_TOOLCHAIN=nightly-2026-08-15 bash "$b/compat.sh"
lean -DwarningAsError=true "$b/Head.lean"
python -B -m "$m.model"
scripts/ci/vigil.sh
python3 -B -m scripts.ci.control_text origin/main
```
