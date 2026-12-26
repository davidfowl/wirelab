[Error response measurements](../../bench/dotnet-error-writes) / [#166](https://github.com/davidfowl/wirelab/issues/166)

# Can the compiled writer change an error response?

The [server](../../src/csharp/ResponseBuffer.cs) writes an error directly to the connection buffer. It saved 504–592 managed bytes per measured failure. Its first implementation broke the connection between the compiled handler and Lean. The reader expected a string concatenation. [#166](https://github.com/davidfowl/wirelab/issues/166) checked the replacement in a temporary build. [#176](https://github.com/davidfowl/wirelab/issues/176) moved the checks to the actual Release assemblies.

Start with this exchange. Each line ends in CRLF except the single body byte.

```http
POST /echo HTTP/1.1
Host: example.org
Content-Length: 2

x
```

The peer ends its write side. The server has received only one of the two promised bytes. If the server has yet to commit a final response, the local [incomplete message policy](../../spec/STREAMING.md) selects a 400. After commitment a second status line would corrupt the response. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) permits an error on an incomplete request. The choice to return an empty 400 here belongs to the project.

```mermaid
flowchart TD
  E["EOF while reading the body"] --> C{"Final reply committed?"}
  C -->|Yes| S["Close without a second response"]
  C -->|No| B["400"]
  R["Explicit rejection"] --> G["Status from the exception"]
  B --> W["WriteError(status)"]
  G --> W
  W --> H["Reset the buffer and write status, Date and Connection: close"]
  H --> L["Append Content-Length: 0 and the empty line"]
  L --> A["Await the transport write"]
```

A second exchange sends an unsupported expectation and a zero-length body. This one takes the explicit rejection branch. Its status is 417. Both failing exchanges must leave the preceding 200 intact when pipelined.

## What each check establishes

| Evidence | Scope |
|---|---|
| [Session reader](../eof_path.py) | Matches the Release `Session` body's exception regions and typed locals. Checks that the write's task goes straight to `AsyncHelpers.Await`. Resuming after that call is the runtime's job, and the proof assumes it. |
| [Release check](../../evidence/check-error-writer.py) | Builds Direct.dll and Http11.dll and extracts instructions from each. [EOFIL](../../lean/EOFIL.lean) checks both filters, the skips, the status choice and the call. [HeadEOF](../../lean/HeadEOF.lean) checks all three head-read sites. |
| [Metadata reader](Reader.cs) | Resolves typed methods, fields, literals and token identities separately from each assembly. Reads the full stored UTF-8 literals, including their trailing NUL. Its output supplies the actual instruction bytes and operands to Lean. |
| [WriterIL](../../lean/WriterIL.lean) | Matches the helper bodies, including the close flag, mutable buffer address, decimal and date formats, field bytes, length, Count, final slice and original transport token. Each literal extent excludes its NUL. |
| [Loopback](wire.py) | Checks the actual Direct.dll replies through EOF. Each wire case runs fresh and after a 200. The Date must round-trip as a 29-byte IMF-fixdate. The bytes before and after it must match exactly. |

`WriterIL.rejection` starts at the status supplied to the exception constructor. It checks that the getter returns the value stored by that constructor. It says nothing about which condition should throw that exception. `WriterIL.early` and `late` distinguish a missing reply from a required silent close. `WriterIL.cut` applies the existing chunk proof to every proper prefix of a complete encoding accepted by its model, for any segmentation satisfying the theorem's premises. The fixed-body example above exercises the same final writer over TCP.

The [fixture separation change](https://github.com/davidfowl/wirelab/commit/1616ab2c)
removed four awaits from `Session`. The Release compiler now saves
state 8 for the error write. It emits single-byte `ldc.i4.8` and
`ldc.i4.7` instead of loads with a separate operand. That moved the
saved awaiter and shortened the dispatcher. The [reader](../eof_path.py)
checks the state at the store and both dispatches, the resume target,
the synchronous completion target and the matching awaiter field.
Both paths must reach `GetResult`. The Lean statements were unchanged.

The decoder recognizes a specific .NET 11 Release instruction sequence. Lean reasons about the corresponding operations under an explicit interpretation. We trust the metadata readers, exception and async runtime contracts, ownership of the input, the behavior of Reset and Reserve, the pool, the formatters and the stream. The proof treats Date bytes as a parameter. It assumes the rejection field remains unchanged between construction and use. It does not verify the GC, successful delivery or every caller. The 505 and application-failure paths retain their [separate transport checks](../../bench/dotnet-error-writes/Exchange.cs).

## What about 200 OK?

The same `ResponseBuffer.Start` appends the first bytes of a normal final
response. [WriterIL.startEncoded](../../lean/WriterIL.lean) checks the
recognized method against a separate description of the status line,
Date field and optional close field. For 200 the description fixes the
whole prefix as one literal. For any other final status it requires the
space after the digits even with no reason phrase (RFC 9112 §4). Both
values of the close flag are covered. The error theorem uses this result
before adding its length and terminator.

This assumes the decimal formatter agrees with the model on valid status
codes, the supplied Date bytes come from the formatter and the buffer
appends succeed. The proof starts at the shared helper. The choice of
arguments by the [normal caller](../../src/csharp/Application.cs) and
the remaining fields are separate obligations. The [public API
experiment](../../bench/dotnet/status_prefix) exercises those calls
on empty responses from 200 through 599.

### Can the model drop a byte even if the DLL is correct?

Yes. In a disposable checkout, change `okData.take 11` to
`okData.take 10` in `lean/WriterIL.lean` and run
`python -B evidence/check-error-writer.py`. This drops the space after
`Date:` only in the interpretation of the 200 branch. The DLL and the
instruction checks still say 11.

We checked both versions against the same extracted Http11.dll data.
The [old theorem](https://github.com/davidfowl/wirelab/blob/ed1ef59/lean/WriterIL.lean#L92-L110)
still passed with the shortened slice. Its premise required a status of
at least 400. The new `startEncoded` failed at 200. This control changes
the interpretation of a correct build. Changing the actual writer is
a separate test.

## Try to break the connection

The runner rebuilds each control separately. A compilation error or failure at a different check does not count as a successful control.

| Controlled change | Required check to fail | Observation on Direct.dll |
|---|---|---|
| Change the fallback literal to 401 | EOFIL.recognizes | Incomplete body returns 401. Explicit rejection still returns 417. |
| Return the saved status plus one | WriterIL.getter | Explicit rejection returns 418. Incomplete body still returns 400. |
| Pass false for close | WriterIL.closes | Connection field missing on both errors, followed by EOF. |
| Change the final length digit to 1 | WriterIL.emptyLength | One byte advertised, zero sent on both errors. |
| Discard the ValueTask | Session reader | Fails before Lean. No timing-dependent TCP failure is required. |

### A control that passed the first proof

At [853cc8f](https://github.com/davidfowl/wirelab/commit/853cc8f), reviewer `observer_review` changed the status getter in a separate Direct.dll build to return the stored value plus one. The call still referred to the correct method. EOFIL, HeadEOF and WriterIL all passed. Both the fresh and pipelined checks observed 418 in place of 417. A second change limited to the 417 case also escaped the proof.

At [eb3423a](https://github.com/davidfowl/wirelab/commit/eb3423a) the same plus-one assembly failed WriterIL.getter. The reader now binds the constructor's field store, the getter's field load and the actual method token in the handler. The incomplete upload still returns 400. Checking that response alone cannot expose this mistake.

### When a control fails for the wrong reason

The [admission control](../../evidence/check-head-eof.py) initializes the commitment flag from the number of requests already served. After two complete replies it suppresses the 400 owed for a partial third head. The changed assignment added eight IL bytes. At 529abc9 the reader rejected the dispatch target at offset 58 because it expected 50. That failure established nothing about the incorrect commitment flag.

At [807e80b](https://github.com/davidfowl/wirelab/commit/807e80b) the reader matches the dispatch block relative to the outer try. It checks both branch destinations and the reset of the same selector field used by the handler. The altered build now reaches the intended `HeadEOF.admitted` check, which fails. Loopback observed a silent close. The other five writer controls still failed where intended. The reader still depends on the compiler emitting the recognized instruction sequence.

## Reproduce

Run from the repository root with the pinned .NET SDK and Lean 4.19.0 on Linux.

```sh
source env.sh
python tools/netns.py python -u evidence/check-error-writer.py --jobs 2
python bench/dotnet-error-writes/run.py --proof --controls
dotnet run --project bench/dotnet-error-writes/transport -c Release
```

The first command checks both Release DLLs and five altered Direct builds. Use `--jobs 1` for serial builds. If the host denies namespace creation, coordinate exclusive use of port 18094 and omit the launcher. All loopback runs acquire the shared test lock. The second command tests both writers on the public API, checks that the historical string build fails the current reader and runs four controls for reset, HEAD, the 505 length and buffer ownership. The last command exercises all seven cases with inline completion, delayed success, I/O failure and cancellation using the public library.

The decoder can reject a correct replacement if compiler output changes. Investigate the new instructions and rerun the controls before extending it. The runner prints each assembly hash. Build paths can affect the public library hash.

Reviewer `err_lifetime` independently reproduced eb3423a from a fresh checkout with .NET SDK 11.0.101 and Lean 4.19.0. Both private Release assemblies passed all three modules. All five altered builds failed at their intended checks. The 20 loopback connections exercised Direct.dll only. The discarded task was checked statically.

Reviewer `observer_review` repeated the Release checks at [5b209ab](https://github.com/davidfowl/wirelab/commit/5b209ab) in a fresh archive with one build at a time. Both assemblies passed and all five altered builds failed at their intended check. An independent stream held the bytes across successful completion, cancellation and I/O failure. Together with inline completion that covered 28 cases. The [permanent check](../../bench/dotnet-error-writes/transport) also requires cancellation to reach the pending transport write.
