[Replay](../README.md) / Kestrel

# Request cases read from Kestrel's tests

[cases.json](cases.json) holds 729 requests taken from Kestrel's own tests in [dotnet/aspnetcore](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel) at the pinned commit, with what each test asserts. 384 carry the test's own bytes. 345 are adapted, and each says how. The [shared runner](../README.md) reads the file as it is. The results are in [RESULTS.md](../RESULTS.md#kestrel-llhttp-and-h11).

## What was and was not done

- The cases were read from the test source at commit `68976ed62489d225a03ed0e267f56ad306d1e267`. Kestrel was not built and no Kestrel test was run. The `kestrel` object of a case is what the test source says, not something we observed.
- [extract.py](extract.py) builds the file. It reads the C# string literals, the `[InlineData]` rows, the shared data sets in `HttpParsingData.cs` and the arguments of `connection.Send(...)`, `Receive(...)` and `ReceiveEnd(...)` with a small reader in [csharp.py](csharp.py). It does not run C#. Where a test builds its input with LINQ or a loop, the script repeats the steps and stops if the source no longer has the lines it copied the steps from.
- We drew 31 cases at random and compared their bytes and expected outcome with the C# source by hand. All 31 matched.
- A misreading of a test helper would not be caught. The helpers we rely on are `SendAll` and `Send`, which join their arguments with CRLF and write them as ISO-8859-1, and `ReceiveEnd`, which reads the given text and then requires the end of the stream ([StreamBackedTestConnection.cs](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/shared/test/StreamBackedTestConnection.cs#L67-L136)).

```
git submodule update --init --depth 1 -- comparison/sources/aspnetcore
python comparison/replay/kestrel/extract.py            # rebuild cases.json and skipped.json
python comparison/replay/kestrel/extract.py --check    # only compare with what is on disk
python comparison/replay/replay.py --self-test comparison/replay/kestrel/cases.json
```

## Kestrel's tests do not run with Kestrel's defaults

Every functional test builds its server from [TestServiceContext](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/shared/test/TestServiceContext.cs#L23-L65). That class changes two settings that decide what a request parser accepts:

| Setting | Kestrel's own default | In the tests | Effect |
|---|---|---|---|
| `EnableChunkedExtensions` | [false](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerOptions.cs#L31-L51) | true | By default a request chunk with any extension gets [400](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L345-L362). The tests accept well-formed ones. |
| `DisableHttp1LineFeedTerminators` | [false](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerOptions.cs#L244-L263): a bare LF ends a line | true: CRLF only | The tests refuse a bare LF. A few tests turn the default back on and say so. |

So a Kestrel test can assert an answer that a default Kestrel would not give. Where the answer of a case depends on a setting that is not Kestrel's default, the case lists it in `kestrel.switches` and its note says what the default does. 58 cases do:

| `switches` entry | Cases | What the test shows | Kestrel's default |
|---|---:|---|---|
| `DisableHttp1LineFeedTerminators=true` | 29 | A line that ends in a bare LF is refused | Accepted |
| `EnableChunkedExtensions=true` | 20 | A well-formed chunk extension is accepted | 400 |
| `AllowHostHeaderOverride=true` | 5 | A `Host` that does not match an absolute-form target is served | 400 |
| `AllowFragmentInRequestTarget=true` | 2 | A literal `#` in the target is served | 400 |
| `RequestHeaderEncodingSelector=Latin1` | 2 | A header value that is not UTF-8 is served | 400 |

The tests that show Kestrel's default for a bare LF are `RequestTests.SingleLineFeedIsSupportedAnywhere` and the `HttpParserTests` whose names say `LineFeedTerminatorEnabled` or `CanEndAfterLineFeedTerminator`. They pass `disableHttp1LineFeedTerminators: false`.

## Where the cases come from

All paths are under `src/Servers/Kestrel`.

| File | Cases | Of those adapted | What the tests cover |
|---|---:|---:|---|
| `test/InMemory.FunctionalTests/BadHttpRequestTests.cs` | 353 | 85 | Bad request lines, versions, header lines, `Content-Length` values, `Host` against the target, fragments, empty lines between requests, the HTTP/2 preface |
| `test/InMemory.FunctionalTests/ChunkedRequestTests.cs` | 64 | 32 | Chunk extensions, bad chunk sizes and data, a last coding that is not `chunked`, chunked on HTTP/1.0, `Transfer-Encoding` with `Content-Length` |
| `test/InMemory.FunctionalTests/RequestTests.cs` | 74 | 14 | Absolute-form targets, keep-alive on HTTP/1.0 and 1.1, `Expect`, unread bodies, a client that half-closes, a TLS hello, bare LF in every position |
| `test/InMemory.FunctionalTests/RequestTargetProcessingTests.cs` | 40 | 16 | Dot segments, percent-encoding and `#` in the target |
| `Core/test/HttpParserTests.cs` | 135 | 135 | The parser alone: valid request lines, header white space, empty values, bare LF with the switch on and off |
| `Core/test/Http1/Http1ConnectionTests.cs` | 57 | 57 | The start line alone: dot segments, invalid targets, a target form the method does not allow. Two header values with bytes above 0x7F |
| `Core/test/MessageBodyTests.cs` | 6 | 6 | The chunked body reader alone: bad and long chunk sizes, a missing CRLF after the data |

531 cases come from functional tests, where a real Kestrel server answers on an in-memory connection. 198 come from tests that call the parser, `TakeStartLine` or a body reader (`level: parser`). Those assert no reply, and the note says so.

The shared rows are in [HttpParsingData.cs](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/shared/test/HttpParsingData.cs). `RequestLineValidData` is a product of four lists with 3,264 rows. We took 49: each list is walked once with the others held at their first value.

## Fields

The runner's schema is in [the folder above](../README.md#case-schema). The `kestrel` object holds the runner's fields and these, which are only recorded:

| Field | Meaning |
|---|---|
| `switches` | Settings that are not Kestrel's defaults and that decide this case. See above. |
| `allow` | The `Allow` value the test asserts with a 405. |
| `goaway` | The test asserts an HTTP/2 GOAWAY frame, not an HTTP/1.1 reply. One case. |
| `level` | `parser` when the test calls the parser and reads no reply. |

A status of 200 comes from the test's handler, so the case says `statusFrom: handler` and the runner compares only accepted or refused. A 400, 405, 431 or 505 is Kestrel's own.

`connection` is read from the reply the test spells out. Kestrel's tests match whole replies, so a reply without a `Connection` line is recorded as `[]`. `closes: true` means the test used `ReceiveEnd` and had not half-closed. `closes: false` is inferred when the last reply the test reads has a whole head and no `Connection: close`.

## Adaptations

| What changed | Cases | Why |
|---|---:|---|
| A request line or header lines completed to a whole request | 192 | The parser tests give the parser one line. The added bytes are `Host` and the empty line, or `GET / HTTP/1.1` and `Host` in front. `Host` is the authority of an absolute-form target, otherwise `localhost`. |
| Empty `Host:` replaced by `Host: localhost` | 79 | Kestrel accepts an empty `Host` value and most of its tests send one. Our servers refuse it, so every such case would say the same thing. The original stays in the file. |
| `Host: localhost` added after the request line | 41 | `TestInvalidHeaders` has no `Host` at all. Not done where the first header line starts with a space, which would fold into the `Host` line. |
| A chunked body put behind a request head | 6 | The unit test gives its body reader the body alone. The head is `POST /echo` with `Host` and `Transfer-Encoding: chunked`. |
| Several writes joined into one | 22 | The test reads a reply between writes. The runner sends once. Ten of these also had the empty `Host` filled in. |
| `Host` and the empty line added to a lone request line | 15 | For lines that are well-formed so far, such as `GET / HTTP/1.2` and `GET /%00 HTTP/1.1`. Kestrel answers on the line alone. A server that waits for the head would say nothing. |

Two tests wait for `100 Continue` and then write the body. The runner does the same with `continueBody`. That is not counted as an adaptation.

## What was left out

[skipped.json](skipped.json) has one entry for each test we looked at and did not take, with a link and the reason. `cases` counts its `[InlineData]` rows, or is 1. The eighteen files that hold no request tests (TLS, responses, logging and so on) have one entry each with the number of tests in it. The script stops if a test method in one of the seven files above is neither a case nor in this list, or if the functional test folder gains a file. The main reasons:

- Tests that set a Kestrel limit to fit their own input (`MaxRequestLineSizeTests`, `RequestHeaderLimitsTests`, `MaxRequestBodySizeTests`, two trailer tests).
- Tests that advance a fake clock between writes (the three timeout files).
- Tests whose handler upgrades the connection, or that check the handler-facing API.
- Parser tests on rows that `BadHttpRequestTests` sends to a server, and tests on input that stops inside a line.
- Three tests that build ten requests in a loop with a counting handler.

## Limits of these cases

- One case is one write, except for the two `Expect` cases.
- The runner compares the first status, the number of replies, how many of them are refusals and the close. It does not compare bodies or other header fields.
- A parser-level case with a `Host` we chose tests our `Host` rules too. `TakeStartLineThrowsWhenMethodNotAllowed` reads 405 from an exception, not from a reply.
- `BadHttpRequestTests.BadRequestIfHostHeaderDoesNotMatchRequestTarget` uses `CONNECT contoso.com` with no port. Our servers refuse that target before they look at `Host`, so those rows agree for another reason.
