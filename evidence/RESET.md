# How can an empty response still need a parser?

A client receives a 205 after GET. Its response uses chunked encoding.
The next octets are the zero chunk, a blank line and the start of the
next response.

```text
0\r\n\r\nHTTP/1.1 200 OK\r\n
```

A client that treats 205 like 204 reports the correct content length.
It leaves the reader on the digit 0. The next status begins at H.
Testing only the length misses the error.

We saw exactly this encoding on [Node in the live comparison](../comparison/boundary#two-ways-to-send-an-empty-205). [The client replay](../spec/OUTBOUND.md#when-can-the-client-report-success) cuts the response at every incomplete position in those five bytes.

## From source to contract

The [Kestrel response checks](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L1200-L1219)
and [functional test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ResponseTests.cs#L864-L902)
distinguish zero from nonzero length on 205. The [CONNECT tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ResponseTests.cs#L642-L669)
exercise 205 among the successful tunnel statuses. Kestrel is a source
of comparison tests only.

[RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6)
forbids a server from generating content in a 205. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
determines which octets form the message body. That list includes 204
in the special no-body case. It assigns an ordinary GET response with
status 205 to the usual framing rules. [RFC 9110 §6.4](https://www.rfc-editor.org/rfc/rfc9110#section-6.4)
distinguishes content from framing and trailers.

| Context | Required boundary in this project |
|---|---|
| GET with 205 and Content-Length zero | Immediately after the head |
| GET with chunked 205 | After the last chunk and complete trailer section |
| GET with 205 and no framing fields | EOF, no reuse |
| HEAD with 205 | After the head, even if a permitted field describes hypothetical framing |
| Successful CONNECT with 205 | Transfer ownership at the end of the head |

Our direct origins expose GET and HEAD on `/status/205` and choose
Content-Length zero. The general one-shot and exchange clients use a
strict local rule. After normal framing succeeds, suppress the response
and fail the exchange if a 205 contained any content. The RFC requirement
above is on the sender. This receiver policy is an additional choice.
It checks decoded payload length after buffering within existing limits.
It does not reject a nonzero HEAD metadata value based solely on this
rule. Existing framing validations still apply.

## Two independent ways to get it wrong

**Reject everything.** A negative-only rule says a 205 with content
must fail. A client that rejects every 205 satisfies that rule.
Removing the clause that accepts an empty response let native Rattle
prove this changed implementation. Lean exhibited two permitted return
values on the same input, 205 and zero bytes. Restoring the clause
made Rattle reject the implementation. It also rejected a second change
allowing one byte of content. [Native results](native-reset.log)

**Stop too early.** Even a correct content decision cannot distinguish
an empty payload after a fully consumed trailer from one reported before
the trailer has arrived. [ResetBoundary](../lean/ResetBoundary.lean)
combines the decision and a reference receiver. For arbitrary modeled
writes, encoded trailer fields and packet segmentation, the successful
empty case returns the exact following bytes. Nonempty content is
withheld. Every proper cut of a modeled empty chunked message withholds
completion. The wrongRole example checks the digit 0 and the following H.
The theorem assumes the receiver starts at the correct position and
uses the modeled chunk grammar. It does not cover arbitrary raw extensions
or prove the socket implementations equal to the reference receiver.

## What reaches the implementations?

* [Native Rattle](../src/rattle/reset/src/lib.rt) proves the total decision
  function. The [message reader](../src/rattle/src/message.rs) calls it after
  buffering decoded content. The [build graph](reset-plan.log) connects
  the library to the application's theorem and verdict.
* [The reader](../verification/reset_extract.py) recognizes a complete Blood
  LLVM function against a [template](../verification/ir/may_publish.template)
  and reads its status and length constants. It inspects two nearby
  argument and branch sequences. It does not establish the provenance
  of every loaded value or correctness of the optimizer.
* The same reader obtains the .NET 11 release CIL bytes, checks the
  method signature and locates the guards and failure branches in
  Receive and Duplex. [Lean](../lean/ResetContent.lean) models the
  restricted instruction shapes and compares their decisions to the
  translated Rattle clauses. Machine inputs must be representable and
  lengths nonnegative. Translation, extraction, compilers, runtime,
  exceptions, IO and full caller refinement remain trusted or open.
* [Controls](check-reset.py) change the LLVM length comparison and
  rebuild C# with 206 in place of 205. Lean rejects both. Only the
  changed C# executable publishes a byte on the controlled 205 reply.
  [Compiled checks](reset-proof.log)

## Replay

After the native build, use the project root.

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -u -m tests.reset_checks
python -u evidence/check-native-grant.py --reset
python -u evidence/check-reset.py
bash verification/prove.sh
```

The last command also prepares the dependencies and checks the
segmentation theorem. The native contract run requires the Bazel
dependencies and checked logic. [Wire cases](reset-wire.log) use a
synthetic peer for response cuts, queued successors and tunnel bytes.
A one-byte write does not imply a one-byte TCP read.

## What if the 205 has no framing fields?

After GET, [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
assigns the rest of the connection to this response. No data available
yet does not establish an empty body. A complete second status line on
that connection counts as content, even with a second request outstanding.
After HEAD the same bytes can start the next response.

[Lean](../lean/ResetBoundary.lean) proves that the model publishes exactly
on clean EOF with an empty stream and a pending request, retaining the
unanswered suffix in order. This assumes the caller selected EOF framing,
accurate transport events, successful reads within resource limits and
eligible requests. The gate has no knowledge of those assumptions.
The model distinguishes a read failure from clean EOF. It abstracts timing
and does not prove the socket implementation or eventual retry.

The [loopback checks](../tests/reset_checks.py) put an interim response
before the 205. Each client recovered the two outstanding safe requests
in order on a fresh connection, with and without an explicit close field.
Both a single H and a complete following response caused rejection on GET.
HEAD preserved the following response on the original socket. The 50 ms
silence check is only a bounded observation. The accepted and rejected
traces also check output, process exit and unexpected connections.

## A correct check on the wrong input

The [dispatch control](check-dispatch.py) substitutes 205 for 204 in the
C# response reader. The rebuilt publication check has identical CIL.
It sees a stage length of zero because the reader skipped the body.
The changed client reports success on both a one-byte fixed body and a
close-delimited H. The original rejects both. Lean now reads the earlier
constant from the compiled decision, rejects its equality to 204 and
computes the erroneous empty role for fixed, chunked and EOF framing.
Run `python evidence/check-dispatch.py native` after building the direct
binaries and .NET inspector. The status and method inputs remain assumptions.
