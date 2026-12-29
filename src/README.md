# HTTP/1.1 implementations

## Which server am I looking at?

Start with the **application** column to build a service. It contains the
handler and depends on the library. The protocol fixtures own special
routes and command-line clients for repeatable wire tests. The store
benchmark starts a separate application built on each public library.

| Language | Public application | Library entry and session | Test fixture | Timed store |
| --- | --- | --- | --- | --- |
| .NET 11 C# | [Hello](../examples/csharp/Program.cs) | [HttpServer](csharp/HttpServer.cs) → [Wire.Session](csharp/Server.cs) | [Program](csharp/Program.cs) → [FixtureApplication](csharp/FixtureApplication.cs) | [Handle](../comparison/boundary/csharp/Program.cs) |
| Blood | [Hello](../examples/blood/main.blood) | [listen](blood/listener.blood) → [serve_exchanges](blood/application.blood) | [main](blood/main.blood) → [Fixture](blood/fixture.blood) | [Store](../comparison/boundary/blood/main.blood) |
| Rattle | [Hello](rattle/examples/hello.rs) | [Server and ServerProtocol](rattle/src/lib.rs) → [worker pool](rattle/src/room.rs) | [main](rattle/src/main.rs) → [adapter](rattle/src/fixture_server.rs) → [response plan](rattle/src/fixture.rs) | [store](rattle/examples/store.rs) |
| [C17 · Linux](c) | [Hello](c/app/example.c) → [echo handler](c/handlers/echo.c) | [wl_serve](c/core/listener.c) → [wl_drive](c/core/connection.c) | [test_listener.c](c/fixtures/test_listener.c) | [`--scale`](../bench/scale/README.md#how-many-workers-help-with-four-senders) |

### How much code does a fixture test exercise?

* **C#** compiles the same session source into two assemblies. The
  [library project](csharp/Http11/Http11.csproj) excludes fixture code.
  Both programs use a [ServerApplication](csharp/ServerApplication.cs)
  to choose how to consume the request and produce a response.
* **Blood** uses [serve_exchanges](blood/application.blood) in both
  programs. The public listener supplies `ApplicationHead`. The
  [fixture](blood/fixture.blood) supplies `FixtureHead` to evaluate its
  route, preconditions and range. Both send ordinary requests through
  the same session and response writer. The fixture reads a body on its
  worker. The public listener can [park a partial upload](blood/idle.blood).
* **Rattle** compiles [ServerProtocol](rattle/src/lib.rs) into both
  targets. The blocking fixture supplies a head callback to
  `session_with`. The [ordinary handler](rattle/src/fixture.rs) receives
  the same Request and returns the same Response type as Hello. Only
  `:wire` includes the command line, routes and fixture adapter.
* **C17** links both programs against [libwirelab.a](c/build.sh). The
  [example](c/app/example.c) serves GET and HEAD on `/` and POST on `/echo`.
  The [fixture](c/fixtures/test_listener.c) adds test routes and the scale store.
  See [the C checks](c/README.md#run-the-linux-listener) for the shared
  Continue and reuse schedules.

The C#, Blood and Rattle paths cover POST /echo and ordinary GET and HEAD /health. Each
session decides when to grant Continue, consumes the body and charges
the request against one connection lifetime. The fixture may finish a
special exchange at the head callback. Conditional refusals can precede
the upload. Range, status and authority demonstrations keep their exact
response formats. The stream and trailer tests observe individual writes
or trailer lines, and CONNECT and Upgrade transfer the reader. A completed
special exchange uses one turn in the same session.

The [paired check](../tests/library/separation.py) runs the same
[48 schedules](../conformance/#can-the-client-wait-for-100-continue)
against both programs. It splits fixed and chunked uploads with and
without waiting for 100 Continue. Both must echo the three bytes
before answering the pipelined `GET /health`.
The fixture returns 200 and the example returns 404. Those status codes
are application policy. Response order is required by RFC 9112 §9.3.2.

```sh
# After building the direct commands and native Hello applications
python -B -m tests.library.separation
python -B -m tests.library.consumers
```

The [two-response control](../tests/library/README.md#does-the-fixture-use-the-public-session)
changes a single lifetime decision in each shared loop. It checks whether
both applications follow the change.

The listeners still schedule work differently. Blood's four fixture workers
keep a fixed exchange deadline. Rattle's blocking fixture uses eight
workers and a ten-second write budget. Each holds a worker while a
connection waits. The public listeners can park connections and resume
work elsewhere. A passing fixture exchange alone cannot establish public listener
behavior. Use the [public handler checks](../tests/library/), the
[portable conformance kit](../conformance/) and the
[store benchmark](../bench/history/) for application claims.

## Application libraries

Start with a [consumer](../examples) and follow its callback into [C#](csharp/HttpServer.cs), [Blood](blood/application.blood), [Rattle](rattle/src/lib.rs) or [C17](c/core/listener.h). See the [findings index](../docs) for the decisions behind the code comments.

To [stream server input](../spec/REQUEST-END.md), use the [async C# handler](csharp/Http11#reading-a-request-as-it-arrives), [Blood read callback](blood#reading-a-request-as-it-arrives), [borrowed Rattle reader](rattle#reading-a-request-as-it-arrives) or [C17 pull handler](c/README.md#streaming). Complete the read or explicitly drain the remainder to keep the connection eligible for reuse.

For streaming server output, start with [C#](csharp/Http11#streaming-a-response), [Blood](blood#streaming-a-response), [Rattle](rattle#streaming-a-response) or [C17](c/README.md#streaming). Each producer writes application bytes. The library owns framing and [the final decision to reuse or close](../spec/OUTBOUND.md#can-a-failed-writer-recover).

For a [client application](../examples/client), open a transport and pass it to [C# ClientConnection](csharp/ClientConnection.cs), [Blood ClientConnection](blood/connection.blood) or [Rattle ClientConnection](rattle/src/connection.rs). Each client takes typed requests and supports buffered replies or [streaming downloads](../examples/client#download-into-a-destination). All three [stream requests](../spec/UPLOAD-SOURCE.md) from an application source.

The application owns the routes. [One regression test](../tests/library/separation.py) requests eight fixture paths on each public example, including a real Upgrade offer and two POST bodies. The examples must return their own 404s and then handle a normal GET on the same connection.

## Protocol fixtures

Follow a `POST /echo` through the four servers. Each connection keeps its own read buffer. The reader must consume exactly one body and leave the next request untouched, even when both arrive in a single read.

| Step | C# | Blood | Rattle | C17 |
| --- | --- | --- | --- | --- |
| Accept a TCP connection | [Listen](csharp/Server.cs) | [main](blood/main.blood) | [listen](rattle/src/fixture_server.rs) | [wl_serve](c/core/listener.c) |
| Read the request line and fields | [RequestLine](csharp/Server.cs) · [ReadLineBytes](csharp/Wire.cs) | [read_fields](blood/server.blood) · [start_line and parse_field](blood/request.blood) | [read_head_capturing](rattle/src/message.rs) | [wl_head_read](c/core/framing.c) · [scanner](c/core/reader.c) |
| Choose the body framing | [Policy.Select](csharp/Policy.g.cs) | [select](blood/policy.blood) | [select](rattle/src/policy.rs) | [framing tables](c/core/policy.h) |
| Consume the body | [Pump](csharp/Server.cs) | [read_body](blood/server.blood) | [Cursor::collect_into](rattle/src/request_body.rs) | [wl_body_read](c/core/body.c) |
| Write the response and decide whether to loop | [Session](csharp/Server.cs) · [FixtureApplication](csharp/FixtureApplication.cs) | [FixtureApp.handle](blood/fixture.blood) · [serve_exchanges](blood/application.blood) | [Ordinary::handle](rattle/src/fixture.rs) · [session_with](rattle/src/lib.rs) | [wl_written](c/core/connection.c) · [exchange](c/core/exchange.c) |

For the other end of the connection, start with the [C#](csharp/RequestOnce.cs), [Blood](blood/request_once.blood) or [Rattle](rattle/src/client.rs) client. The [wire tests](../tests) exercise both sides. [Verification tools](../verification) extract selected decisions for Lean. The [comparison projects](../comparison) run separately.

## Send one request

All three direct clients accept `request PORT METHOD TARGET [NAME VALUE]...`.
With a direct server listening on 18094, run these commands from the project root.

```sh
printf 'hello' | src/blood/wire request 18094 POST /echo Content-Type text/plain
dotnet src/csharp/bin/Release/net11.0/Direct.dll request 18094 HEAD /health </dev/null
src/rattle/bazel-bin/wire request 18094 OPTIONS '*' </dev/null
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

For a quick check of the three direct fixtures, stop manual listeners
and run the [native demo](../docs/guide.md#run-the-three-server-demo)
and streaming checks from the repository root.

```sh
source env.sh
./demo.sh --build
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.direct_checks
```

The longer sequence below runs in a subshell with the **rustc compatibility build**.
It exercises protocol behavior without checking native Rattle contracts.
Use `./verify.sh native` for the full [verification run](../verify.sh).
The `--direct` flag on `upload_checks` skips Kestrel and the Blood HTTP package.

```sh
(
set -e
source env.sh
dotnet build src/csharp -c Release
(cd src/blood && blood check && blood lint && blood build -o wire)
rustc --edition=2024 -A dead_code src/rattle/src/main.rs -o src/rattle/compat
export RATTLE_EXE=src/rattle/compat
python -m tests.client.upload_checks --direct
python -m tests.framing.line_checks
python -m tests.framing.extension_checks
python evidence/check-ext.py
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
bash verification/prove.sh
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
)
```

The upload command reads up to 8192 bytes locally before selecting framing.
Empty input uses Content-Length 0. Nonempty input uses Expect and chunked
encoding. It sends one POST to /echo and stages the response before exposing
it to stdout. All three accept fixed, chunked and close-delimited 200 replies.
Each caps the decoded body at 16 MiB. The socket deadlines do not guarantee
a bound on blocking local stdin or stdout. The [streaming senders](../evidence/STREAMING-REFUSAL.md) read responses concurrently after a grant. Replay, worker cleanup and reuse after upload remain open. [Source study and proof scope](../evidence/EXPECT.md).

## Reading responses

The [public pipeline APIs](../examples/client#pipeline-a-batch) expose a completed prefix and report an unanswered suffix. They never retry automatically.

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

After `./demo.sh --build`, start one loopback fixture with a command below.
Stop it before running the automated tests, which manage their own listeners.

| Command | Port | Concurrency | Time budgets for `POST /echo` after the head |
| --- | ---: | --- | --- |
| [`./demo.sh serve csharp`](csharp/FixtureOptions.cs) | 18094 | Four asynchronous slots | [Initial body budget of 30 s](csharp/ServerOptions.cs), then a separate 30 s write budget |
| [`./demo.sh serve blood`](blood/fixture.blood) | 18095 | Four workers | [One 30 s deadline](blood/application.blood) shared by body and reply |
| [`./demo.sh serve rattle`](rattle/src/fixture_server.rs) | 18092 | [Eight workers](rattle/src/phase.rs) | [Initial body budget of 30 s](rattle/src/lib.rs), then a separate 10 s write budget |

All three allow 10 seconds for the head and up to 1,000 requests per
connection. [C#](csharp/Server.cs) and [Rattle](rattle/src/request_body.rs) add one second
for every 64 KiB of body content received. See [public listener defaults](../docs/ARCHITECTURE.md#plain-c-on-linux)
for the limits that apply to applications.

The three protocol fixtures implement [four target forms](../spec/TARGETS.md),
restricted ASCII names and bracketed IPv6, fixed bodies and [ordered transfer-coding lists](../evidence/CODINGS.md) with a
chunked decoder. They [refuse chunk extensions in requests](../spec/FRAMING.md#what-about-values-that-almost-parse).
The clients [parse extensions in replies](../spec/EXTENSIONS.md).
Trailers stay separate from the initial fields. The fixtures accept GET and HEAD on `/health`, `/authority`, `/status/204`,
`/status/205` and `/status/304`, and POST on `/echo`, `/stream` and [`/trailers`](../spec/TRAILERS.md).
[Resource OPTIONS and 405](../spec/METHODS.md) report the same Allow list. Unsupported methods get 501.
The [entity-tag checks](../spec/CONDITIONS.md) and [date checks](../spec/VALIDATORS.md) run before the application
receives content. A plain GET to /status/304 now returns 200. Send
`If-None-Match: *` to obtain 304. The same applies to /health.
[Byte ranges](../spec/RANGES.md) apply to GET on both immutable routes. With the C# listener running, the commands below each print a line containing `206 1 1-1` followed by `k`. The Rattle command uses the native build.

```sh
dotnet src/csharp/bin/Release/net11.0/Direct.dll range 18094 1 1
src/blood/wire range 18094 1 1
src/rattle/bazel-bin/wire range 18094 1 1
```

The /echo handler stages data before success. The /stream handler commits
the head before completion and withholds the last chunk on errors.

The readers recognize [IPvFuture literals and empty URI ports](../spec/TARGETS.md).
For application routes, start with the [library examples](../examples).
The [shutdown contract](../spec/SHUTDOWN.md#may-a-handler-outlive-its-connection)
explains what each public listener waits for during graceful shutdown.
Additional transfer decoders remain open.
[Two-write tests](../tests/direct_checks.py) cut four sample requests at every
byte boundary and append a second request. TCP may coalesce the writes.
These are integration tests, not evidence of exhaustive transport schedules.

## Opaque streams

After starting a direct listener, the `handoff connect PORT` and
`handoff upgrade PORT` client commands copy stdin into the local echo
fixture and its output to stdout. Use 18094 for C#, 18095 for Blood or
18092 for Rattle. Port 18093 is reserved for the scripted
origin. [Handoff specification](../spec/HANDOFF.md) covers eligibility,
half-close, buffering and remaining proof obligations.
The [status and intent experiment](../evidence/SWITCHES.md) checks the 101 decision and the ordinary response guard separately.

## What the compiler checks establish

[prove.sh](../verification/prove.sh) builds Direct.dll and extracts instructions and table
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

[GuardIL](../lean/GuardIL.lean) checks
the ordinary response field lookup using the compiled table and instruction
bytes. A disposable assembly changes the upload and response lookup tables.
Each proof checks its own method separately. The upstream classifier and
the calling code still require refinement. [Direct client test run](../evidence/direct-responses.log).

## Field limits and transfer acceptance

[Section limits](../spec/SECTIONS.md) apply to both directions, including
trailers. Run `python -m tests.framing.section_checks`, `python -m tests.framing.transfer_checks` and `python -m tests.server.preference_checks`.
[Admission](../lean/Admission.lean) and [CapabilityIL](../lean/CapabilityIL.lean)
connect the observed coding transition, message framing and decoder
capability lookups to a token-list specification. The C# method check covers the decoder lookup. Run `bash verification/prove.sh` for the method proofs,
the [compiled async caller check](../evidence/CALLER.md) and three temporary
builds that change the caller while preserving the lookup methods.

See [Date generation and freshness](../spec/DATE.md) for the wall-clock assumption and checks on final responses.

[Expect list handling](../evidence/EXPECT.md#which-request-heads-qualify) uses a direct CIL check over classified request members. Run `python -m tests.server.invitation_checks` after building.

The [strict CRLF scanner](../evidence/LINES.md) uses the same generated byte decisions with a zero content limit immediately after counted chunk data.

[Resource capabilities](../spec/METHODS.md) add two independent C# checks. Run
`python evidence/check-methods.py` after `bash verification/prove.sh` to compare
the compiled Allow strings with the routing decisions and exercise a build
that advertises a refused method. The direct Linux test harness uses
per-port locks shared by build copies under the same workspace root.
