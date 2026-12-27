# What should EOF do after we move the wait?

The [lower-memory C# build](../) waits for input in a smaller method.
The original proof followed one caller, `Session`. Now the first wait
is in `Session`, the retry is in `ProcessRequest`, and `RequestLine`
handles incomplete lines. Checking just one of those methods misses the
decision about whether to write a response.

## One byte changes the answer

WireLab ignores one leading empty line under
[RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2).
For this server, EOF while waiting between requests closes silently.
Once a request has started, the local policy for an incomplete head is
an empty 400 response and close. Assume an otherwise valid prefix, no
earlier error, no cancellation and no final response sent.

| Bytes before EOF | Where EOF arrives | Result |
|---|---|---|
| No bytes | Session waits for the first byte | Silent close |
| `\r` | Line reader waits for LF | 400 |
| `\r\n` | ProcessRequest waits again | Silent close |
| `\r\nG` | Second request-line read | 400 |
| `GET /health HTTP/1.1\r\n` | First header field read | 400 |

A readiness read of zero bytes cannot establish EOF. The assumption
about `Fill` concerns its **completed operation**, including the
positive-length receive when needed. On success it leaves input for
the line reader. A buffered successor also satisfies that condition.

## From the assembly to the bytes

1. [handoff.py](handoff.py) checks the compiled Session control flow.
   The admitted path sets the deadline and awaits Fill. A failed wait
   disposes the shutdown registration and rethrows EOF. Success passes
   the registration and counter to the awaited exchange. A null result
   exits. Only a value can reach the next quota decision.
2. [The head extractor](../../../../../../verification/head_path.py)
   binds the three RequestLine calls, their arguments and projections,
   the optional CRLF branch and the catch that wraps incomplete lines.
   [The body extractor](../../../../../../verification/eof_path.py)
   checks the Pump and WriteError awaits, filter regions, commit stores,
   cleanup handlers and the nullable return sites. The original entry
   points still require the shipping layout. The split checks opt in
   explicitly.
3. [SplitHead.lean](SplitHead.lean) checks the actual prefetch sequences,
   reset, arguments and exception wrapper. `exactAfter` uses the same
   independent requirement as [HeadEOF](../../../../../../lean/HeadEOF.lean)
   for any number of completed nonempty lines and unfinished bytes.
   `response` connects this decision to the checked error writer for
   arbitrary supplied Date bytes.
4. [EOFIL](../../../../../../lean/EOFIL.lean) checks the body filters
   and [WriterIL](../../../../../../lean/WriterIL.lean) checks status
   selection and serialization. The compiler shortened a selector store
   and load when it moved the handler. Both encodings use the same
   typed slot. The default 400 operand now counts back from the fixed
   getter and writer suffix. The existing proper-prefix theorem for
   chunked bodies runs against both layouts.

## Can we tell the difference?

Both fixtures passed **312 loopback cuts each**. The checks vary the
cut, optional CRLF and zero, one or two prior requests. Both also sent
400 on an incomplete chunked body after 100 Continue. Five disposable
[altered builds](build.py) produced the following observations.

| Single change | What rejected it | Observed over TCP |
|---|---|---|
| Drop the retry Fill | Lean `SplitHead.retryIdle` | EOF after CRLF produced 400 |
| Invert the empty-line test | Compiled branch check | CRLF alone produced 400 and a complete request line alone closed silently |
| Start committed after two earlier requests | Initial store check | The third incomplete head lost its 400 |
| Reverse the body EOF filter | Lean `EOFIL.translates` | No 400 after 100 Continue |
| Invert the nullable result test | Session branch check | The second pipelined GET lost its reply |

The last control changes exactly one byte of the Session method body,
from `brtrue.s` to `brfalse.s`. The [driver](check.py) rejects any other
difference there. An unrelated compiler or Lean failure cannot stand
in for the named rejection.

The stock fixture and library passed the original proofs. The split
fixture, public library and two measured inputs passed the split
checks. The SHA-256 prefixes of the latter were `2ad498fe3b922960`
for the [JIT store](../trials.jsonl) and `93ce66322050b4f4` for the
[Native AOT compiler input](../native/trials.jsonl). The TCP cuts
ran on the Release fixtures. The [native schedules](../native/) are
a separate check.

## Where the argument ends

The inspector and its mapping from IL to the model are trusted. The
checks identify specific calls, slots and branches. They assume CLR
exception and await behavior, successful cleanup and writes, and that
the committed bit describes the final response. They do not establish
that invariant on every application path. The quota check recognizes a
single Debit store and the return convention. A full lifecycle proof
still needs the remaining branches, cancellation, shutdown, Continue,
handoffs and application behavior. Native compilation, the GC and the
OS remain trusted. This work leaves the listener unchanged and
[#296](https://github.com/davidfowl/wirelab/issues/296) open.

## Reproduce

Use the repository's .NET 11.0.101 SDK, Lean 4.19 and a checkout with
7b391216 available. Build outside the isolated network namespace.

```bash
set -e
source env.sh
mod=bench.deployment.heap.sustained.parked.proof
work=$(mktemp -d)
python -B -m "$mod.build" "$work"
python -B -m "$mod.check" "$work"
python tools/netns.py python -B -m "$mod.live" "$work"
```

To check the exact managed binaries from fresh [JIT](../#replay-or-repeat)
and [Native AOT](../native/#reproduce) runs, keep their private work
directories as `$jit` and `$aot`. Compare the printed library hashes
with the corresponding trial records.

```bash
python -B -m "$mod.check" "$work" \
  --jit "$jit/sources/split/jit/Http11.dll" \
  --native-input "$aot/split/Http11.dll"
```

The original controls also passed. Run them from the repository root.

```bash
dotnet build verification/inspect -c Release --disable-build-servers
dotnet build src/csharp -c Release --disable-build-servers
mkdir -p ../scratch
python tools/netns.py python -B evidence/check-head-eof.py
python tools/netns.py python -B evidence/check-error-writer.py
python tools/netns.py python -B evidence/check-eof.py
```
