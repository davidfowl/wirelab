# Can a C# handler run after a badly ended header line?

**No, under the assumptions below.** Whatever bytes a client sends, and however the network cuts them, a handler runs only after a head in which every line ended in CRLF. There is no bare LF and no bare CR in it. This is our first proof from the wire to the handler ([#298](https://github.com/davidfowl/wirelab/issues/298)).

[CVE-2022-35256](https://www.cve.org/CVERecord?id=CVE-2022-35256) and [CVE-2023-30589](https://www.cve.org/CVERecord?id=CVE-2023-30589) are about this rule. llhttp, the parser in Node.js, ended a header line at something other than CRLF. A proxy in front could then see one request where Node saw two.

We prove our own rule. We did not reproduce Node's bug, and Node has fixed it.

## What is proved?

| Step | What the compiled code does | Proof |
|---|---|---|
| 1. Byte | One table says what each byte may do, with and without a CR before it | [StrictLineIL](../lean/StrictLineIL.lean) |
| 2. Line in one read | A search for the first byte that is not text, then the table | [BufferedLine](../lean/BufferedLine.lean) |
| 3. Line in many reads | The loop in `Wire.ReadMore` gives the same line for every way to cut the bytes | [SplitLine](../lean/SplitLine.lean), new |
| 4. Request line | Splits in three, or throws | [RequestLineIL](../lean/RequestLineIL.lean) |
| 5. Head to handler | Every path through `Wire.Session` to a handler call has read a request line, then fields, then the empty line | [HeadPaths](../lean/HeadPaths.lean), new |

`HeadPaths.handled` says exactly what was read before the call: at most one empty line, a request line, nonempty field lines and one empty line. `HeadPaths.noBareLineEnd` is the CVE rule.

For step 5 [an extractor](../verification/head_reads.py) exports all 1,012 instructions of `Session`, with every place each one can go next. That includes the ways an exception can go. Lean follows them all. Both sides of a branch count as possible, unless it asks whether a line is empty.

**Is it true of anything?** A model that never reached a handler would pass too. `HeadPaths.reached` replays one ordinary request to each of the three handler calls.

## Does it notice a mistake?

Run `python evidence/check-head-paths.py`. It breaks the source in three ways and builds each one. Each build answers 200 to a request that the real server refuses with 400.

| Change | Rejected by |
|---|---|
| Accept a bare LF | The extractor. The compiled reader no longer matches [its listing](../verification/head_reads.cil) |
| Copy bytes without a check after a CR | Lean, `SplitLine.afterCR` |
| Dispatch before the empty line | Lean, `HeadPaths.checked` |

## What do we assume?

- **The compiler below .NET IL.** We check IL, not the machine code that the JIT or Native AOT makes from it.
- **The .NET library and awaits.** Spans, copies and `IndexOfAny` do what they say. [We test the awaits](../verification/runtime_await).
- **Step 3 models a listing.** Every instruction of the four reader methods must match the listing. That the Lean model says the same as the listing was checked by reading, not by proof. The same holds for the request line in step 4.
- **`Wire.Fill`.** It puts the next bytes from the socket in an empty buffer, in order, and throws at the end of the stream. We read it and test it with cut input. It is not proved.
- **No other method takes input early.** The extractor stops if `Session` calls a method of the connection that is not on its reviewed list.

## What is not covered?

- Bodies, chunks and trailers
- What the handler is told about the head, such as names and values
- Blood and Rattle. They have the byte table and [tests for this rule](CVE-MATRIX.md), but no proof of the way to the handler
- `ServerApplication.ObserveHeader`, which the test fixture uses to see each field as it arrives. The public library does not offer it
- The callback that creates the application object for a request. It runs after the request line
