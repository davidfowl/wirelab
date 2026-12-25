[Error response measurements](../README.md) / [#166](https://github.com/davidfowl/http11/issues/166)

# Can the compiled writer change an error response?

The [private writer](../ErrorWriter.cs.in) saves 504–592 managed bytes on the measured error paths. That change also invalidated an existing proof connection. The shipping reader expects a string concatenation at the point where the private build calls `WriteError(Int32)`. The two builds need different instruction checks.

Start with this exchange. Each line ends in CRLF except the single body byte.

```http
POST /echo HTTP/1.1
Host: example.org
Content-Length: 2

x
```

The peer ends its write side. The server has received only one of the two promised bytes. If the server has yet to commit a final response, the local [incomplete message policy](../../../spec/STREAMING.md) selects a 400. After commitment a second status line would corrupt the response. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) permits an error on an incomplete request. The choice to return an empty 400 here belongs to the project.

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
| [Session reader](session.py) | Matches the actual Release state machine's exception regions and typed locals. Checks the synchronous completion branch, saved awaiter, state dispatch, restoration and GetResult of the write. |
| [Private adaptation](check.py) | In a temporary copy of [EOFIL](../../../lean/EOFIL.lean), replaces only the old call sequence at the end of the expected outer pattern. Keeps the status selection, branch skips, both filters and proper-prefix theorem. The unchanged [HeadEOF](../../../lean/HeadEOF.lean) also runs on both private assemblies. |
| [Metadata reader](Reader.cs) | Resolves typed methods, fields, literals and token identities separately from each assembly. Reads the full stored UTF-8 literals, including their trailing NUL. Its output supplies the actual instruction bytes and operands to Lean. |
| [WriterIL](WriterIL.lean) | Matches the helper bodies, including the close flag, mutable buffer address, decimal and date formats, field bytes, length, Count, final slice and original transport token. Each literal extent excludes its NUL. |
| [Loopback](wire.py) | Checks the actual Direct.dll replies through EOF. Each wire case runs fresh and after a 200. The Date must round-trip as a 29-byte IMF-fixdate. The bytes before and after it must match exactly. |

`WriterIL.rejection` starts at the status supplied to the exception constructor. It checks that the getter returns the value stored by that constructor. It says nothing about which condition should throw that exception. `WriterIL.early` and `late` distinguish a missing reply from a required silent close. `WriterIL.cut` applies the existing chunk proof to every proper prefix of a complete encoding accepted by its model, for any segmentation satisfying the theorem's premises. The fixed-body example above exercises the same final writer over TCP.

The decoder recognizes a specific .NET 11 Release instruction sequence. Lean reasons about the corresponding operations under an explicit interpretation. We trust the metadata readers, exception and async runtime contracts, ownership of the input, the behavior of Reset and Reserve, the pool, the formatters and the stream. The proof treats Date bytes as a parameter. It assumes the rejection field remains unchanged between construction and use. It does not verify the GC, successful delivery or every caller. The 505 and application-failure paths retain their [separate transport checks](../Exchange.cs).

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

At [cccfbbc](https://github.com/davidfowl/http11/commit/cccfbbc), reviewer `observer_review` changed the status getter in a separate Direct.dll build to return the stored value plus one. The call still referred to the correct method. EOFIL, HeadEOF and WriterIL all passed. Both the fresh and pipelined checks observed 418 in place of 417. A second change limited to the 417 case also escaped the proof.

At [46a7c49](https://github.com/davidfowl/http11/commit/46a7c49) the same plus-one assembly failed WriterIL.getter. The reader now binds the constructor's field store, the getter's field load and the actual method token in the handler. The incomplete upload still returns 400. Checking that response alone cannot expose this mistake.

## Reproduce

Use the repository SDK and Lean 4.19.0 on Linux. Run from the repository root. The two commands have different expected outcomes for the private DLL.

```sh
source env.sh
folder=bench/dotnet-error-writes
python "$folder/run.py" --proof --controls
python tools/netns.py python -u "$folder/proof/check.py" --jobs 2
```

The first command preserves the historical failure of the stock reader on the new call and the existing three transport controls. The second checks both private DLLs, then runs the five altered Direct builds. Use `--jobs 1` for serial builds. If the host denies namespace creation, coordinate exclusive use of port 18094 and omit the launcher. All loopback runs acquire the shared test lock. The runner prints each assembly hash. Build paths can affect the public library hash.

The private reader can reject a correct replacement if compiler output changes. Investigate the new instructions and rerun the controls before extending it. The shipping writer and its proof reader are unchanged.

Reviewer `err_lifetime` independently reproduced 46a7c49 from a fresh checkout with .NET SDK 11.0.101 and Lean 4.19.0. Both private Release assemblies passed all three modules. All five altered builds failed at their intended checks. The 20 loopback connections exercised Direct.dll only. The discarded task was checked statically.
