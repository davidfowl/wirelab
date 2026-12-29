# What did we write before the download failed?

A client downloads a file. The last byte of the file reaches disk. Can the application publish it?

Consider the bytes after a 200 response head with `Transfer-Encoding: chunked`. Each row extends the previous one. Imagine the peer closes the connection there.

| Bytes received | Destination | Completed response | Next request allowed by framing |
|---|---|---|---|
| `1\r\na` | `a` | No | No |
| `1\r\na\r\n0\r\n\r` | `a` | No | No |
| `1\r\na\r\n0\r\n\r\n` | `a` | Yes | Only if otherwise persistent, with no observed close or extra bytes |

The last LF changes the answer without changing the file. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires the delimiter after the chunk and a complete trailer section. [Section 8](https://www.rfc-editor.org/rfc/rfc9112#section-8) covers incomplete messages. The [case ledger](../evidence/CASES.md) tracks why we check both boundaries separately, including h11 CVE-2025-43859 and Tomcat CVE-2023-46589. Those cases motivate the checks. Passing this example establishes no CVE reduction.

## When is a write already too late?

Change the status to 205 Reset Content. [RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6) forbids the server from generating content. For an ordinary GET, [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) still supplies the framing rules. A valid zero chunk can have trailers.

Our client policy is to reject nonempty 205s **before writing any content**. We ask the existing content predicate whether even one byte is allowed. If it says no, the decoder gets a zero content budget. A positive length or chunk fails before delivery. A close-delimited 205 needs orderly EOF with no content. A zero-length chunk still starts the trailer reader.

We [rebuilt the .NET client](../evidence/check-download.py) with the early budget check removed. Its final validation still ran. For both a fixed-length response and a chunked response the observations were identical except for the write.

| .NET build | Reported failure | Refused reuse | Destination in hex |
|---|---|---|---|
| Original | Yes | Yes | Empty |
| Late check only | Yes | Yes | `61 00 ff 0d 0a` |

A buffered API could hide those five bytes by discarding a private buffer. A streaming API cannot undo a caller's writes. That changes the specification of an observable failure.

## What does a caller own?

[Choose the API for your language](../examples/client#download-into-a-destination). The destination receives decoded body bytes, including bodies from error responses such as 404. Here “decoded” means HTTP message framing has been removed. A content coding such as gzip remains. Status, ordered fields, trailer fields and a byte count become available on successful completion.

* For a file, write to a temporary location. Check completion and application status, finish and close the file, then publish it. Discard the temporary file on failure. The library leaves flushing and closing to the caller.
* A destination error or framing failure during the exchange retires the connection. An earlier prefix can remain. With close-delimited data, even orderly EOF cannot distinguish an intentionally short representation from every network interruption.
* The clients cap decoded replies at 16 MiB. [A caller can set another limit](CLIENT-POOL.md#how-large-may-it-be). The C# client awaits each write before reusing the input buffer. A destination ignoring cancellation can hold it indefinitely. Blood callbacks and native Rattle writers are synchronous. Bound their waits in the application.

## What did we establish?

| Evidence | Scope |
|---|---|
| [ResetContent.streaming](../lean/ResetContent.lean) and [the compiled decisions](../evidence/RESET.md) | Selecting a zero or ordinary limit with the one-byte predicate gives the same size permission as testing the entire length. The native Rattle contract covers the predicate. The call order in each pump needs separate evidence. |
| [Download.lean](../lean/Download.lean) | For already identified body slices, accepted writes preserve order across segmentations. The model separates delivery from completion and reuse. It assumes correct boundaries, end events and destination outcomes. It does not prove extraction of payload bytes or runtime buffer lifetimes. |
| [Portable observer](../conformance#stream-a-reply) | For eight annotated replies, cut the input at each byte with FIN or error. Check the prefix, first write, trailer count, terminal result and reuse. Further cases cover destination refusal, extra bytes, 205 and late framing failures. Prompt first delivery is a library policy. |
| [.NET lifetime checks](../tests/library/csharp/DownloadChecks.cs) | Suspend a destination while it holds the input slice, try a second request and cancel the first. Only releasing the destination allows the cancelled exchange to finish. |
| [Allocation experiment](../bench/csharp#client-downloads) | Compare the two public .NET calls at the same sizes with inline I/O. It measures managed allocations on the calling thread. |

Run from the repository root after [building the adapters](../tests/library) and the .NET inspector.

```sh
python conformance/download.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --download
python conformance/download.py -- tests/library/blood/checks --download
python conformance/download.py -- src/rattle/bazel-bin/handler_checks --download
python evidence/check-download.py
python evidence/check-reset.py
python evidence/check-native-grant.py --reset
python conformance/check.py --lean
```

See [the controlled reader](CLIENT-EOF.md) for the difference between an extra byte on the wire and one the client actually fetched.
