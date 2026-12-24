# Direct HTTP/1.1 implementations

[How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](../evidence/BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

The target owns the state machine, wire grammar, framing, serialization,
timeouts and decisions about persistence. Operating system sockets and
language runtime primitives remain trusted. HTTP libraries may participate
as external comparators and test observers only.

| Target | Implemented without an HTTP package | Work remaining |
|---|---|---|
| [C# on .NET 11](csharp/Program.cs) | [TCP listener](csharp/Server.cs), TCP upload client, CRLF reader, status and field validation, [response reader](csharp/Response.cs) with streaming and pipelining, generated policy and Expect tables | General client, remaining server grammar and end-to-end proof |
| [Blood](blood/upload.blood) | [TCP listener](blood/server.blood), TCP upload client with [direct head parser](blood/head.blood), [bounded socket operations](blood/transport.blood), [response reader](blood/exchange.blood) with streaming and pipelining and generated Expect table | General client, remaining server grammar and end-to-end proof |
| [Rattle source](../rattle/src/main.rs) | Dialect client and server with own wire parser and serializer | [Native program and five component libraries](../evidence/NATIVE.md). End-to-end verification and remaining RFC coverage open |

The [Kestrel project](../kestrel) including its custom middleware and
HttpClient commands, and the [Blood HTTP package adapter](../blood-http)
are comparison paths. They cannot discharge a direct implementation
requirement. Kestrel comparison measurements include our middleware unless
explicitly indicated. Existing benchmark rows and historical proof results
retain their original scope.

## Send one request

All three direct clients accept `request PORT METHOD TARGET [NAME VALUE]...`.
With a direct server listening on 18094, run these commands from the project root.

```sh
printf 'hello' | direct/blood/wire request 18094 POST /echo Content-Type text/plain
dotnet direct/csharp/bin/Release/net11.0/Direct.dll request 18094 HEAD /health </dev/null
rattle/bazel-bin/wire request 18094 OPTIONS '*' </dev/null
```

The client reads stdin to EOF, then sends to IPv4 loopback only. Use
a canonical decimal port from 1 through 65535. The response is one
ASCII line with status, space, byte count and LF, followed by those
binary bytes. A completed HTTP error response also uses this format.
A local failure exits nonzero.

Supply a token method and an encoded origin-form path with optional query.
Only OPTIONS permits an asterisk. This command excludes CONNECT and TRACE.
It rejects content for GET, HEAD, DELETE and OPTIONS. POST, PUT and PATCH
include a length even with empty input. Other methods include a length
for nonempty input. These are choices for this command. Use the dedicated
handoff, streaming and Expect commands for those exchanges.

Field names are tokens. Values may contain printable ASCII and HTAB.
Order and repetition are preserved, and the caller remains responsible
for field-specific syntax and whether a field can repeat. The client
reserves Host, Connection, Content-Length, Transfer-Encoding, TE, Trailer,
Upgrade, Expect, Keep-Alive and Proxy-Connection. It generates the authority,
requests close, and makes no automatic retry. It stages up to 16 MiB of
request content and buffers the response. The single-request sender [monitors for early errors](../evidence/DUPLEX.md) while writing. The network deadlines do not
bound waits for stdin or stdout. See the [field-count proof and its
caller counterexample](../evidence/REQUEST-FIELDS.md).


## Run independently

From the project root in the provisioned environment, use the checked-in
generated tables and the following commands. No Kestrel or HTTP package
build is required for this test.

```sh
source env.sh
dotnet build direct/csharp -c Release
(cd direct/blood && blood check && blood lint && blood build -o wire)
rustc --edition=2024 -A dead_code rattle/src/main.rs -o rattle/compat
python -m tests.client.upload_checks --direct
python -m tests.framing.line_checks
python -m tests.framing.extension_checks
python evidence/check-ext.py compat
python -m tests.client.client_pipeline
python -m tests.client.dispatch_checks
python -m tests.client.notice_checks
python -m tests.client.retry_checks
python -m tests.streaming.handoff_checks
python -m tests.streaming.upgrade_checks
python -m tests.client.switch_intent
bash evidence/check-handoff.sh
python -m tests.client.reply_errors
bash evidence/check-outstanding.sh
python -m tests.direct_checks
python -m tests.server.metadata_checks
bash direct/prove.sh
python evidence/check-upgrade.py
python evidence/check-intent.py
python evidence/check-dispatch.py compat
python evidence/check-notice.py
python evidence/check-interim-close.py compat
bash evidence/check-expect.sh
python -u -m tests.client.grant_checks
python -u evidence/check-grant.py compat
bash evidence/check-chunk-stream.sh
python -u -m tests.streaming.chunk_stream_checks
python -u -m tests.server.drain_checks
python -u evidence/check-eof.py
```

Without --direct the test also starts the two comparison servers.
Use `./verify.sh native` for the required native gate.

The upload command reads up to 8192 bytes locally before selecting framing.
Empty input uses Content-Length 0. Nonempty input uses Expect and chunked
encoding. It sends one POST to /echo and stages the response before exposing
it to stdout. All three accept fixed, chunked and close-delimited 200 replies.
Each caps the decoded body at 16 MiB. The socket deadlines do not guarantee
a bound on blocking local stdin or stdout. The [streaming senders](../evidence/STREAMING-REFUSAL.md) read responses concurrently after a grant. Replay, worker cleanup and reuse after upload remain open. [Source study and proof scope](../evidence/EXPECT.md).

## Reading responses

The direct `exchange HEAD GET` command reads two final responses from the
scripted loopback origin on 18093. It sends one request at a time and
writes the status and decoded length as one ASCII line followed by the
payload. `pipeline HEAD GET` uses the same record format and sends up to
16 safe requests before reading any replies. It switches to serial
[bounded recovery](../evidence/RETRY.md) on a closing reply or clean
EOF before a new response. Both commands stage each
response until completion. `download` performs a single GET and emits raw
provisional data immediately. Its exit code is the completion signal.
[Queue proofs and limits](../evidence/OUTSTANDING.md).

## Listeners and tested scope

Use `dotnet direct/csharp/bin/Release/net11.0/Direct.dll serve` on
127.0.0.1 port 18094 or `direct/blood/wire serve` on 18095. The dialect
server listens on 18092. Each test starts and stops its own process.

The new C# and Blood servers implement [four target forms](../spec/TARGETS.md),
restricted ASCII names and bracketed IPv6, fixed bodies and [ordered transfer-coding lists](../evidence/CODINGS.md) with a
chunked decoder. They validate [token and quoted extension values](../spec/EXTENSIONS.md), consume
trailers separately, reject selected forbidden trailer names, and never
merge trailers into the initial fields. GET and HEAD on /health, /authority,
/status/204 and /status/304, POST /echo, POST /stream and [POST /trailers](../spec/TRAILERS.md) are available.
[Resource OPTIONS and 405](../spec/METHODS.md) report the same Allow list. Unsupported methods get 501.
The [entity-tag checks](../spec/CONDITIONS.md) and [date checks](../spec/VALIDATORS.md) run before the application
receives content. A plain GET to /status/304 now returns 200. Send
`If-None-Match: *` to obtain 304. The same applies to /health.
[Byte ranges](../spec/RANGES.md) apply to GET on both immutable routes. With the C# listener running, the commands below each print a line containing `206 1 1-1` followed by `k`. The final command assumes the compatibility build.

```sh
dotnet direct/csharp/bin/Release/net11.0/Direct.dll range 18094 1 1
direct/blood/wire range 18094 1 1
rattle/compat range 18094 1 1
```

The /echo handler stages data before success. The /stream handler commits
the head before completion and withholds the last chunk on errors. Each
socket serves up to 100 requests. Four workers bound concurrent sessions.
The head deadline is ten seconds and the body and reply share thirty seconds.

The readers recognize [IPvFuture literals and empty URI ports](../spec/TARGETS.md).
Additional transfer decoders, general applications, additional response encoders
and graceful drain remain open. Byte, field and request limits are implementation policy.
[Two-write tests](../tests/direct_checks.py) cut four sample requests at every
byte boundary and append a second request. TCP may coalesce the writes.
These are integration tests, not evidence of exhaustive transport schedules.

## Opaque streams

After starting a direct listener, the `handoff connect PORT` and
`handoff upgrade PORT` client commands copy stdin into the local echo
fixture and its output to stdout. Use 18094 for C#, 18095 for Blood or
18092 for the dialect service. Port 18093 is reserved for the scripted
origin. [Handoff specification](../spec/HANDOFF.md) covers eligibility,
half-close, buffering and remaining proof obligations.
The [status and intent experiment](../evidence/SWITCHES.md) checks the 101 decision and the ordinary response guard separately.

## What the compiler checks establish

[prove.sh](prove.sh) builds Direct.dll and extracts instructions and table
cells from that assembly into an isolated Lean workspace. The [selector](../lean/Selector.lean)
covers 48 classified inputs. [Quota](../lean/Quota.lean) checks three counter
methods and proves a prefix property for a modeled serial driver.
[GateIL](../lean/GateIL.lean) checks six upload gate cells and derives
at-most-once release and an equivalence to the independent allowed trace
relation. A second C# build that releases on a hint fails the proof.
[Run log](../evidence/direct-proof.log).

Assumptions include reflection and metadata, array contents remaining
unchanged, the restricted CIL interpreter, correctly classified arguments,
and calls in the modeled order. Actual parsing, runtime, scheduling,
method invocation and socket effects are outside these proofs.

[GuardIL](../lean/GuardIL.lean) adds the sixth direct CIL method. It checks
the ordinary response field lookup using the compiled table and instruction
bytes. A disposable assembly changes the upload and response lookup tables.
Each proof checks its own method separately. The upstream classifier and
the calling code still require refinement. [Direct client test run](../evidence/direct-responses.log).

## Field limits and transfer acceptance

[Section limits](../spec/SECTIONS.md) apply to both directions, including
trailers. Run `python -m tests.framing.section_checks`, `python -m tests.framing.transfer_checks` and `python -m tests.server.preference_checks`.
[Admission](../lean/Admission.lean) and [CapabilityIL](../lean/CapabilityIL.lean)
connect the observed coding transition, message framing and decoder
capability lookups to a token-list specification. The ninth C# method
check covers the decoder lookup. Run `bash direct/prove.sh` for the method proofs,
the [compiled async caller check](../evidence/CALLER.md) and three temporary
builds that change the caller while preserving the lookup methods.

See [Date generation and freshness](../spec/DATE.md) for the wall-clock assumption and checks on final responses.

[Expect list handling](../evidence/EXPECT.md#which-request-heads-qualify) adds a tenth direct CIL check over classified request members. Run `python -m tests.server.invitation_checks` after building.

The [strict CRLF scanner](../evidence/LINES.md) uses the same generated byte decisions with a zero content limit immediately after counted chunk data.

[Resource capabilities](../spec/METHODS.md) add two independent C# checks. Run
`python evidence/check-methods.py` after `bash direct/prove.sh` to compare
the compiled Allow strings with the routing decisions and exercise a build
that advertises a refused method. The direct Linux test harness uses
per-port locks shared by build copies under the same workspace root.
