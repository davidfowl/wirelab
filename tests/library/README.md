# Application boundary tests

For [C17 on Linux](../../src/c), run the [request-boundary exercise](../../spec/README.md#try-the-same-request-on-c17)
or the [portable server suite](../../conformance/README.md#run-the-c17-server).
The [C runner](../../src/c/tests/listener_checks.py) registers a temporary port
and supplies the appropriate adapter to the shared checks. The three-client
pairing matrix below covers C#, Blood and Rattle.

To test host lifecycle, run the [24 shutdown schedules](../../spec/SHUTDOWN.md#reproduce) against the public listeners. Each test host implements the [same control protocol](../../conformance#graceful-shutdown-adapter) and counts entries to the queued handler. Wire output alone cannot detect all late dispatches.

Build the [examples](../../examples) in Release mode for C#, as hello for Blood and with the :hello target for Rattle. Stop any manually started listeners. From the repository root run

```sh
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel build :hello)
python -m tests.library.consumers
```

Pass csharp, blood or rattle to select a subset. BLOOD_EXAMPLE and RATTLE_EXAMPLE override executable paths. The runner starts and stops each listener on loopback.

The [external examples](../../comparison/VALIDATION.md) compare a normal response to an unsupported Upgrade with the broader upstream expectation, then send the same body using two different encodings.

[consumers.py](consumers.py) checks HEAD with a successor, 100 Continue, binary echo, trailers, routing, closure and premature EOF. It splits a fixed-length request at every byte offset into two writes. TCP can combine the writes. The check observes responses and their boundaries, without assuming the server made two reads.

## Listener startup and retry

Build the hello examples above and the three graceful shutdown adapters. Run the [startup checks](startup.py) on Linux. Pass `csharp`, `blood` or `rattle` to select one implementation.

```sh
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :handler_checks)
python -m tests.library.startup
```

For each of the six hosts, the test holds a loopback port open while starting the host on that address. The host must exit with status 1 and write nothing to stdout. The test keeps stdin open so an adapter waiting for a command cannot pass by seeing EOF. The C# console hosts report the occupied port on stderr. Callers of the library still receive the socket exception.

The test then releases the port and launches a fresh process on the same address. The ordinary example must serve `Hello World!` and close cleanly. The graceful adapter runs [shutdown.held.finish](../../conformance#graceful-shutdown-adapter), completes an admitted request and restarts in the same process. The restarted application must answer `new`. This checks recovery after a bind conflict. The separate [Rattle startup test](rattle_startup.py) exercises failures during worker creation.

### When a worker cannot start

Use Linux with procfs, prlimit and strace supporting `--kill-on-exit`.
Build the native Rattle handler checks first. The optional final command
uses the built Vigil tool to judge the live observations.

```sh
python -m unittest tests.library.test_rattle_startup
python -m tests.library.rattle_startup
python -m tests.library.rattle_startup --judge
```

The [adapter](../../src/rattle/checks/shutdown.rs) binds the port and
calls the ordinary or graceful listener. A healthy launch measures the
virtual address space with eight children waiting on the poll set and
the size of each stack mapping. For each failure position the runner
gives a fresh process enough room for the preceding stacks plus half a
stack. An allocator or runtime change can require a new calibration.

Each failure must follow a successful listen and creation of the epoll
set and wakeup descriptor. Graceful shutdown also duplicates the
listener. No child may accept, wait in epoll or register the listener
before the pool starts. The host reports the launch error and stays
alive while the driver waits for all children to retire. Only standard
input, output and error may remain open. Binding the same port cannot
detect a leftover event descriptor. The unit controls pass a real poll
set, wakeup descriptor or socket to a waiting child to test the inventory.

On 28 December 2026 the [native handler build](../../evidence/server_build/rattle.json)
at `36dd3e5e` matched its separate verdict and the earlier digest at
`ca6abbd3`. Both revisions have the same Rattle sources. The build used
the same audited action replay and cached dependencies. All 16 attempts
failed at the intended stack reservation (8,400,896 bytes per stack).
Each let the caller rebind before process exit. Every subsequent
unrestricted restart served a checked 200, body and EOF.

[Vigil](../../spec/vigil/rattle_startup.vigil) judged all 16 observation
sequences. The driver records the error report, remaining child and
descriptor counts, rebind and process exit in observation order. The
ticks measure order only. The driver separately checks the system
calls, task identities and HTTP exchange.
See [what the join guarantees](../../spec/SHUTDOWN.md#what-does-joining-a-thread-actually-guarantee).

## Preserving the accept queue

The [supervisor loss experiment](activation/failover) extends the checks below to a supervisor that exits between workers. It tests the two waiting connections separately from a fresh health check.

On Linux, run the [supervisor](../../evidence/check-listener-activation.py) from the repository root with the configured toolchains. It builds [C#](activation/csharp) and [Blood](activation/blood) in a temporary directory.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :activation :handler_checks)
python evidence/check-listener-activation.py --rattle src/rattle/bazel-bin/activation --build-control
```

Omitting `--rattle` runs the C# and Blood pair. Use `--only csharp`, `--only blood` or `--only rattle --rattle PATH` to select a library. The [Rattle adapter](../../src/rattle/checks/activation.rs) runs in both buffered and streaming modes. The full matrix visits every ordered pair of the four adapters in both overlap orders. Both [handover schedules](../../spec/ACTIVATION.md) require the original queued client to receive a complete response from the next generation. A control discards just that client. The C# checks also let the deadline expire with a chunked upload waiting for the replacement.

For Rattle, the parent checks a blocking descriptor is rejected without changing its flags. It verifies an empty server drains even with one nanosecond of grace, an idle client yields its slot, and a warm connection can resume with an upload before a new GET arrives. A 150 ms expiry interrupts the admitted upload while preserving the queued GET. The supervisor accepts a final request after the last child has exited.

`--build-control` compiles an altered copy of the native library and requires the parent to detect shutdown of the shared kernel socket. For an existing native execution root pass `--rattle-base PATH` and its audited `--rattle-graph PATH`. Use `--broken-rattle PATH` to repeat just that control with a previously built mutant alongside the normal tests.

By default each adapter runs ten extra A → B → A pairs on one socket. Each swap sends four GETs and four distinct uploads while there is no worker. All eight must connect once, receive the expected body and see EOF. A refusal, reset, wrong generation or timeout fails the run. Use `--pairs 0` to skip those batches. These labels distinguish same-build processes. The batches do not measure availability under continuous load.

## Request lines and field ownership

The [C# request checks](csharp/RequestLineChecks.cs) give the server a complete buffer or one byte per read. They inspect both requests after the connection has been disposed. Method case, the encoded target, authority and opaque field bytes must survive reuse of the read buffer. The checks also cover the line length limit, malformed whitespace, EOF and a bodyless HEAD error.

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-line
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll field-names
```

The modes `close-delimited` and `listener-stop` of the same program check a [reply that ends when the server closes](csharp/CloseDelimitedChecks.cs) and that a [stop ends the listener call with a cancellation](csharp/ListenerStopChecks.cs). `response-edges` checks the [response writer at its exact limits](csharp/ResponseEdgeChecks.cs). All three came from [faults that no test noticed](../../evidence/MUTATION.md).

Use the [portable server profile](../../conformance#run-just-the-public-servers) to check the same whitespace policy over sockets in all three languages. The [request-line proof](../../spec/START-LINES.md) explains why a later check can mask a change in the splitter.

## Streaming server input

Start with the [C# reader](csharp/RequestBodyChecks.cs), [Blood callback](blood/request_body.blood) or [Rattle reader](../../src/rattle/checks/request_body.rs). Each adapter runs on its own loopback port.

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-body
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :handler_checks)
python conformance/request_body.py -- tests/library/blood/checks --request-body
python conformance/request_body.py -- src/rattle/bazel-bin/handler_checks --request-body
python conformance/request_body.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --request-body
```

The .NET in-process transport varies the maximum read size from one byte to the entire request pair. The [48 TCP exchanges](../../conformance#stream-a-request-into-a-handler) pause delivery until the application enters the handler and reads the first byte. The [negative control](../../spec/REQUEST-END.md) changes the close decision in a temporary build.

## Client pipelines

[.NET](csharp/PipelineChecks.cs), [Blood](blood/pipeline.blood) and [native Rattle](../../src/rattle/checks/pipeline.rs) submit the same batch and record each final before reporting completion. The [portable observer](../../conformance#pipeline-requests-on-one-connection) waits for the complete batch before writing a single reply. Build the three adapters as above.

```sh
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll pipeline
python conformance/pipeline.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --pipeline
python conformance/pipeline.py -- tests/library/blood/checks --pipeline
python conformance/pipeline.py -- src/rattle/bazel-bin/handler_checks --pipeline
python conformance/pipeline_write.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --pipeline-write
python conformance/pipeline_write.py -- tests/library/blood/checks --pipeline-write
python conformance/pipeline_write.py -- src/rattle/bazel-bin/handler_checks --pipeline-write
```

The [write observer](../../conformance#stop-a-pipeline-write) exercises all proper prefixes and successful widths. Each adapter also runs local controls before accepting input. [.NET](csharp/PipelineWriteChecks.cs) suspends a write or flush during cancellation. [Blood](blood/pipeline.blood) sets a virtual deadline. [Rattle](../../src/rattle/checks/pipeline.rs) exercises late completion, interruption and failure.

After building the [client and server pairs](#client-and-server-pairs), run `python -m tests.library.pipelines`. The [test relay](pipelines.py) collects all three replies from each origin and closes the downstream connection after one, two or three. [What the 27 exchanges establish](../../spec/CLIENT-PIPELINE.md#did-the-server-process-the-unanswered-requests) · [Proof and mutation checks](../../spec/CLIENT-PIPELINE.md#reproduce).

## Client and server pairs

With the servers above built, run the [public client applications](../../examples/client) against them.

```sh
dotnet build examples/client/csharp -c Release
dotnet build tests/library/csharp -c Release
(cd examples/client/blood && blood build -o client)
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :client_example :handler_checks)
python -m tests.library.clients
dotnet run --project tests/library/csharp -c Release -- client
```

[SourceChecks](csharp/SourceChecks.cs) checks 200 .NET request wire images, the [cursor on error](../../spec/UPLOAD-SOURCE.md), pending reads, refusal and cancellation. The loopback test streams four uploads for each of nine client/server pairs and checks a subsequent GET on each connection. The separate [portable adapter](../../conformance#how-far-can-a-client-read-from-an-upload) checks source ownership, reply length and connection state over 67 schedules per client.

[clients.py](clients.py) verifies both Rattle binaries against their verdicts. Each client must reject seven invalid requests before sending a byte. One requests Expect with an empty body. Each of nine pairs then runs GET, HEAD, binary POST, GET and a missing resource on one connection. On a fresh connection it runs a binary POST with Expect followed by a GET. Both must permit reuse. The exact response record checks for lost bytes, a HEAD body and accidental route sharing. The [C# stream checks](csharp/ClientChecks.cs) force read-ahead, a pending operation, concurrent access, preflight failure, a final at zero interim budget and cancellation while waiting for 100. [ClientUploadChecks](csharp/ClientUploadChecks.cs) suspends the write while delivering a complete reply one byte at a time or in one block. It tests both sides of the 400 cutoff and holds the request buffer beyond cancellation. For an independently scripted origin, run the [portable client profiles](../../conformance#client-adapter) including [blocked uploads](../../conformance#uploads-with-simultaneous-responses).

## Fixture isolation

Build the [standalone programs](../../README.md#explore-the-protocol-fixtures) and the examples above. Run `python -m tests.library.separation` with the native Rattle example. This checks for known route, address and client markers in the consumer artifacts and requires positive matches in each standalone build. It runs each fixture and app with the [same 48 pipelines](../../conformance/#can-the-client-wait-for-100-continue), then verifies that the handler still receives all eight paths, including `/handoff` with a complete Upgrade offer. A binary string scan cannot establish the absence of arbitrary code.

### Does the fixture use the public session?

The original implementations already passed the paired pipelines. Two
loops can agree on every example. [The control](session_control.py)
changes only the decision to close after a request inside the shared
session, leaving the configured limit untouched. Both programs must now
stop after the second response. Run from the repository root with the
pinned toolchains. Each altered build goes into a disposable directory.

```sh
python -B -m tests.library.session_control blood standard --pair src/blood/wire examples/blood/hello
python -B -m tests.library.session_control rattle standard --pair src/rattle/bazel-bin/wire src/rattle/bazel-bin/hello
python -B -m tests.library.session_control blood altered --build
python -B -m tests.library.session_control rattle altered --build
```

The client waits for 100 Continue before sending a fixed or chunked
binary echo. It pipelines GET /health and one more POST /echo. The first
two requests leave the connection open. In the ordinary build the third
reply closes it. In the altered build the second must announce close and
reach EOF without a third reply. The fixture still returns 200 for health
and Hello still returns 404. Replacing either altered program with an
ordinary one should fail the close check.

This tests one decision in the two [session paths](../../src/#how-much-code-does-a-fixture-test-exercise).
It cannot certify all dispatch paths or transfer evidence about the
blocking fixture's worker occupancy to a different listener.

## Independent connections

After building the three hello examples above, build the stores and run the [listener checks](isolation.py).

```sh
dotnet build comparison/boundary/csharp -c Release
(cd comparison/boundary/blood && blood build -o store)
(cd src/rattle && bazel build :store)
python -m tests.library.isolation
python -m tests.library.isolation_control
```

The [listener policy](../../spec/CONNECTIONS.md) counts accepted connections through teardown. The default is 128 in C# and 512 in [Blood](../../src/blood/listener.blood) and [Rattle](../../src/rattle/src/phase.rs). C# allows up to 16,384. The [isolation checks](isolation.py) explicitly set eight places in Blood and Rattle to match their eight workers. The [Blood refill trial](../server/admission/handover/window/watch/batch/qualification/) also tests all 512 places without an override. A successful TCP handshake alone can mean the client is still in the backlog.

| Listener state | What the test requires |
| --- | --- |
| At least one slot free | A fresh GET finishes through EOF in under one second. Every held connection still serves a second GET. Each trial starts a new process so previous teardowns cannot fill the last slot. |
| All slots idle after a GET | No retirement before a waiter arrives. After at least 100 ms idle, prefer the longest waits. The [idle check](idle_slots.py) staggers the youngest peer, requires it to survive and reuses every survivor. One waiter costs at least one connection and at most an eighth at these test limits. |
| All slots serving uploads | Each peer receives 100 Continue and withholds its one body byte. The next GET must stay unanswered for 250 ms. Once the first uploader resumes, its echo, closing GET and the waiting client's complete response must finish within one second. Only then may the remaining uploads resume. |

The [control](isolation_control.py) sets the C# example to 129 slots in a temporary build and keeps the test's expectation at 128. Only a complete extra reply with every original upload still usable counts as detecting excess service. A timeout, reset or failed build fails the control. The 250 ms observation can miss a server that admits the extra request but delays its reply.

The store check holds one upload after 100 Continue until another connection completes a PUT. Both must read each other's updates. To include production engines, build the [comparison programs](../../comparison/boundary) and run

```sh
python -m tests.library.isolation --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx"
```

Run `dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll producer-close` to [pause a response producer](../../spec/PRODUCER-CLOSE.md) until the client sends another request. It checks who owns the connection after a producer throws, cancels itself or returns short.

Run `python -m tests.library.teardown` to check [closure with late bytes](../../spec/TEARDOWN.md) against the public examples. The test requires exactly one reply and EOF even with a second request larger than the read-ahead buffer.

Run `dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll simulation` to serve whole C# connections on a [manual clock](csharp/ManualClock.cs) and a [scripted stream](csharp/ScriptedStream.cs), with no socket and no waiting. The `schedule` argument adds a handler that answers late or fails, a client that stops reading or leaves, and a host that cancels. A seed picks every step and which ready continuation runs next, all on one thread. The checks are rules, such as replies in order, one handler at a time, and each deadline cutting off at exactly its own limit. The `stream-schedule` argument does the same for the streaming API: the handler reads the upload a piece at a time and writes the reply a piece at a time, and the seed decides how those interleave with the clock, a stalled reader and a cancel. `python evidence/check-simulation.py` requires nineteen altered servers to fail one of the three.

Run `python -m tests.library.client_reuse` to check that the three clients [send nothing on a connection that holds unasked bytes](../../spec/CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for) or has ended, before a send, a pipeline and an upgrade. `python evidence/check-client-reuse.py` removes each check in turn, in all three languages, and requires the test to fail. Run `python -m tests.library.client_framing` for [repeated and empty framing values in a response](../../spec/FRAMING.md#the-same-rule-for-responses). Run `python -m tests.library.client_close` for [a request that says close](../../spec/CONNECTIONS.md#how-does-a-caller-say-that-a-request-is-the-last). Run `python -m tests.library.client_long` for [long replies read straight into the body](../../bench/clients#which-system-calls-does-a-request-need): where each read ends, cut replies, one byte too many, and a 16 MiB length that never arrives.

Run `python -m tests.library.framing_edges` to send [lengths, chunk sizes and empty lines that almost parse](../../spec/FRAMING.md#what-about-values-that-almost-parse) to the public examples. Each came from a CVE in another server. `python evidence/check-framing-edges.py` requires 21 altered C#, 20 altered Blood and 21 altered Rattle servers to fail it. [The table](../../evidence/MUTATION.md#altered-builds-in-three-languages) says which. Run `python -m tests.library.legacy` to check that an [HTTP/1.0 client](../../spec/START-LINES.md#http10-clients) asking for a streamed reply gets no chunks.

Run `python -m tests.library.client_rules` to compare every byte the public clients send, and to give them folded fields, invalid lengths and odd reason phrases. `python evidence/check-client-rules.py` breaks one rule at a time in each library and requires the test to notice.

Run `python -m tests.library.upload_trailers` to send [trailers after an upload](../../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end). A peer checks every byte of 16 trailer sections and 11 refused announcements per client. Then each client sends trailers to a handler on each server. The peer also refuses an upload halfway and expects no last chunk. `python evidence/check-upload-trailers.py` removes ten checks, one at a time, from each client and requires the test to notice.

Run `python -m tests.library.interim` to check that a caller sees [each interim reply as it arrives](../../examples/client/README.md#see-early-hints-as-they-arrive). The peer waits for the client to print a hint before it sends anything else. `python evidence/check-interim.py` removes five rules, one at a time, from each client and requires the test to notice.

Run `python -m tests.library.client_pool` for the [connection pool](../../spec/CLIENT-POOL.md): reuse, the maximum, waiting, stale connections, a request that must not be sent twice and 1,000 waiting requests on a few threads.

Run `python -m tests.library.client_hosts` for [one client that serves many hosts](../../spec/CLIENT-HOSTS.md): which spellings are one host, both limits, who goes first and what stays behind. `python evidence/check-client-hosts.py` alters each of the five clients in 11 to 14 ways and requires the test to notice. `python -m tests.library.client_hosts_tls` runs the same cases over TLS for all three.

Run `python -m tests.library.client_large` to send and receive [more than 4 GiB](../../spec/CLIENT-POOL.md#how-large-may-it-be) through each client in little memory, and to check where its limits end. `python evidence/check-client-large.py` alters each client in nine or ten ways and requires the test to notice.

Run `python -m tests.library.client_shared` for the rules that bind any sender or recipient: bare CR and LF, control bytes, numbers past every integer, trailers, versions, and fields from the caller that would break the head. `python -m tests.library.client_handshake` checks [a caller's own fields on an Upgrade or CONNECT](../../examples/client#adding-fields-to-a-handshake) and the refusal it gets back. `python -m tests.library.client_hold` keeps the client process alive and waits for the library to close a connection it will not use again, after a send and after a pipeline.

Run `python -m tests.library.rfc9112` to send the requirements of RFC 9112 and RFC 9110 that no other test held to the public examples. [Which test holds each requirement of the RFC?](../../evidence/RFC9112.md) lists every one. All three servers must give the same answer, and seven rules, such as the form of the status line and the date, are checked on every reply. Requirements the servers do not meet are in `GAPS` with their issues. The test requires today's answer for those, so a fix must move the row. Add `--record` to print the answers without judging them. `python evidence/check-rfc9112.py` checks the list against the tests.

Run `python -m tests.library.cve_public` to send the [CVE regressions that only ran on the fixtures](../../evidence/CVE-MATRIX.md) to the public examples: line endings, chunk delimiters, folded lines, trailer limits, coding lists and unused bodies. `python evidence/check-cve-public.py` requires 17 altered C#, 17 altered Blood and 17 altered Rattle servers to fail it. The module lists the records it cannot show and one [recorded difference](https://github.com/davidfowl/wirelab/issues/109).

Run `python -m tests.fuzz.differential --seed 1 --cases 4000` to send generated and damaged requests to all three servers and compare every reply. [The fuzzer's notes](../fuzz/README.md) say what it compares and what it has found. `python evidence/check-fuzz.py` requires it to catch 13 altered parsers in each of the three languages within that budget.

Run `python -m tests.library.response_injection` to check that a handler [cannot split a response](../../spec/RESPONSE-FIELDS.md#can-a-handler-split-a-response) with a control byte in a field. `python evidence/check-response-injection.py` removes the check from each library and requires the test to fail.

Run `python -m tests.library.targets` to check [which authority a handler sees](../../spec/TARGETS.md#which-authority-does-a-handler-see) that an [`https` target gets 421](../../spec/TARGETS.md#what-does-an-https-target-get) and that [`%00` is refused](../../spec/TARGETS.md#can-a-target-hold-an-encoded-nul). Run `python -m tests.library.early_refusal` to check that [a bad line is refused when it arrives](../../spec/TEARDOWN.md#when-is-a-bad-request-refused). Run `python -m tests.library.upgrade_required` to check that [a 426 names its protocol](../../spec/HANDOFF.md#what-does-a-426-say) or becomes a 500. `python evidence/check-targets.py` takes ten rules out of each library in turn, and two more out of Rattle. Each altered build must fail for the reason we expect.

`python -m tests.library.native COMMAND...` runs any of these commands against C# programs built with Native AOT.

Run `python -m tests.library.quiet_connections` to check that Blood and Rattle serve [far more connections than they have workers](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). `python -m tests.library.slow_heads` and `slow_bodies` check the same for [requests that arrive slowly](../../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow), and `slow_replies` for [clients that read slowly](../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly) from both servers. `large_replies` checks clients that ask again after a large reply. `shared_replies` checks content that a handler [sends without a copy](../../src/rattle/README.md#sending-stored-content). `pieces` checks [replies made one piece at a time](../../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes), and `received` checks [uploads taken the same way](../../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives). The separate [ordered capacity test](../server/slow_replies/) checks the exact interrupted peers and each pipelined successor with one worker.

Run `python -m tests.library.idle_slots` to check that a new client gets in when [idle clients hold every slot](../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot). `python evidence/check-idle-slots.py` rebuilds C# with five faults, Blood with six, and Rattle with three using rustc. Both 10 ms variants must fail the [early retirement check](../../spec/CONNECTIONS.md#how-can-we-tell-whether-a-connection-closed-too-soon).

Run `python -m bench.recovery --trials 1` on Linux for [four competing clients](../../bench/RECOVERY.md), an unread echo and interrupted uploads.

## Client downloads

Use the same three test binaries as the handoff checks below. Pass `--download` to [observe each destination](../../spec/DOWNLOAD.md) across 2,447 schedules per client. The [portable protocol](../../conformance#stream-a-reply) records the first write and the accepted prefix even on failure. Run `dotnet run --project tests/library/csharp -c Release -- client` for [pending-write cancellation and buffer ownership](csharp/DownloadChecks.cs).

## Public client handoff

Build the [three direct servers](../../src) and the public client probes. From the repository root run

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll client
python conformance/handoff.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --handoff
(cd tests/library/blood && blood build -o checks)
python conformance/handoff.py -- tests/library/blood/checks --handoff
(cd src/rattle && bazel build :handler_checks)
python conformance/handoff.py -- src/rattle/bazel-bin/handler_checks --handoff
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.library.handoff
```

[HandoffProbe](csharp/HandoffProbe.cs) checks preflight, cancellation, ownership when disposal races a read, empty and short reads, and refusal of further HTTP operations. The [native probe](../../src/rattle/checks/handoff.rs) checks local validation, connection retirement, transport lifetime, empty reads and restoration of the read timeout. The [Blood probe](blood/handoff.blood) records descriptor closure, outbound data and short reads through its network layer. The [portable observer](../../conformance#transfer-a-client-connection) runs 841 boundary and refusal cases, 1,000 status decisions and 1,964 [Upgrade field schedules](../../conformance#check-the-same-upgrade-fields-in-both-roles) for each client. Run `python evidence/check-blood-handoff.py` to reproduce the [299 omission](../../spec/HANDOFF.md#what-did-841-handoff-tests-miss) and the compiler rejection of a moved handle. [Loopback](handoff.py) sends an HTTP-looking prefix and 256 KiB of binary data through CONNECT and Upgrade to each fixture. The three public servers add 18 direct exchanges and 18 switches after a HEAD/GET batch to the 18 fixture exchanges.

The same run checks [4,080 close decisions and read schedules](../../conformance#scope-the-close-exception) and [50 CONNECT cases per client](../../conformance#choose-a-connect-destination) with a separate proxy address. For the live intermediary and three public origins, follow the [nginx comparison](../../comparison/connect).

[Four additional exchanges per client](../../conformance#check-a-counted-echo) cover the protocol after a successful Upgrade. The live `batch-upgrade` probe waits for the expected echo before sending FIN. Run the [proxy comparison](../../comparison/upgrade) separately to see what happens if it finishes sending early.

Use the same binaries for the [post-batch observer](../../conformance#switch-after-a-pipeline). It attempts a switch even when the batch failed. The captured bytes must show that retirement prevented any additional writes.

```sh
python conformance/pipeline_handoff.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --handoff
python conformance/pipeline_handoff.py -- tests/library/blood/checks --handoff
python conformance/pipeline_handoff.py -- src/rattle/bazel-bin/handler_checks --handoff
```

## Public server handoff

The [.NET callback](../../src/csharp/Http11#accepting-a-protocol-switch) gets the read-ahead and the duplex transport after the switching head flushes. Build from the repository root with the pinned SDK and Lean available.

```sh
dotnet build src/csharp -c Release
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll server-handoff-lifetime
python conformance/server_handoff.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --server-handoff
python evidence/check-server-handoff.py
```

For Rattle, build with the native toolchain and run the same adapter protocol.

```sh
(cd src/rattle && bazel build :handler_checks)
python conformance/server_handoff.py -- src/rattle/bazel-bin/handler_checks --server-handoff
python evidence/check-native-grant.py --outbound
python evidence/check-rattle-borrow.py
python evidence/check-handoff-gate.py
```

For [Blood](../../src/blood#accepting-a-protocol-switch), build the probe and check the [offer experiment](../../spec/HANDOFF.md#can-a-server-select-an-unoffered-protocol). The last command makes temporary builds and requires Lean.

```sh
(cd tests/library/blood && blood build -o checks)
python conformance/server_handoff.py -- tests/library/blood/checks --server-handoff
python evidence/check-blood-server.py
```

The [.NET](csharp/ServerHandoffProbe.cs), [Blood](blood/server_handoff.blood) and [Rattle](../../src/rattle/checks/server_handoff.rs) probes each record the callback's exact input and flush positions in 3,486 [portable schedules](../../conformance#transfer-a-server-connection). [Lifetime tests](csharp/ServerHandoffLifetime.cs) exercise overlapping operations, invalid response metadata, deadlines and an abandoned read. A [counter reset](../../spec/HANDOFF.md#can-a-line-break-change-the-decision) tests both the client and server with the same repeated fields. The [two other changed builds](../../spec/HANDOFF.md#how-could-the-proof-pass-with-a-missing-flush) distinguish a wrong decision from an early callback. The loopback command above also runs all three clients against all three public servers in both modes.

## EOF and client reuse

To separate read-ahead from the bytes still waiting in the transport, run the [controlled read check](../../conformance#control-the-last-read). Each probe ([.NET](csharp/WindowProbe.cs), [Blood](blood/window.blood), [native Rattle](../../src/rattle/checks/window.rs)) observes the published body, fetched count and ability to send. When the client retires it also attempts another send and requires a local refusal.

```sh
python conformance/window.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --window
python conformance/window.py -- tests/library/blood/checks --window
python conformance/window.py -- src/rattle/bazel-bin/handler_checks --window
```

Add `--endings` before `--` to [pair each prefix with EOF and a read error](../../conformance#distinguish-a-read-error-from-eof). The 745 read widths and 1,572 terminal schedules run on scripted transports.

Build the three handler targets below. The same test programs expose [C#](csharp/EofProbe.cs), [Blood](blood/eof.blood) and [native Rattle](../../src/rattle/checks/eof.rs) client probes. Each calls the public send method twice on one connection, even after failure. See [what the adapter reports](../../conformance#eof-and-a-second-send) and [how to replay one missing byte](../../spec/CLIENT-EOF.md#reproduce).

## Handler errors and configured limits

The [handler tests](handlers.py) use test applications in [C#](csharp/Program.cs), [Blood](blood/main.blood) and [native Rattle](../../src/rattle/checks/handler.rs). Each listener accepts two requests per connection with a three-byte body limit and a four-byte shared reservation limit.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -m tests.library.handlers
python -m tests.library.admission
python conformance/run.py admission -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll
python conformance/run.py admission -- tests/library/blood/checks
python conformance/run.py admission -- src/rattle/bazel-bin/handler_checks
```

[Admission](admission.py) sends two competing heads before reading either answer. Exactly one upload fits. It also pauses a response producer in each library while a second client requests capacity. The [portable profile](../../conformance#buffered-admission-adapter) uses named peers to fix the order of decisions and test release after successful output, producer failure and incomplete input. The [dispatch experiment](../../bench/csharp/DISPATCH.md) isolates scheduling on .NET 11.

For every status from 100 through 600, the application returns either zero or three bytes to GET and HEAD. A successor in the same write must produce a complete second response after accepted output. Rejected output must produce a single empty 500 and close. [The writer contract](../../spec/OUTBOUND.md) explains the choices. Separate checks exercise custom framing fields, a newline in a value, the body limit before 100 Continue and connection quota.

The compatibility path uses rustc without the native contract.

```sh
out=$(mktemp -d)
rustc --edition=2024 -A dead_code --crate-name http11 --crate-type=lib src/rattle/src/lib.rs -o "$out/libhttp11.rlib"
rustc --edition=2024 src/rattle/checks/handler.rs --extern http11="$out/libhttp11.rlib" -o "$out/rust"
RUST_CHECKS="$out/rust" python -m tests.library.handlers rust
```

## Response field limits

Build the three handler test programs above. The [budget tests](response_limits.py) check 288 cases per language. The test handler at `/budget/{status}` uses `X-Count` to request repeated short fields and each `X-Pad` to request a single field of a given value length. The [worked example](../../spec/SECTIONS.md#how-many-fields-can-a-handler-return) shows how this fills the section without exceeding the request limit.

```sh
python -m tests.library.response_limits
```

For the cross-language replay, also [build the native protocol fixtures](../../comparison/boundary#reproduce-the-run). The test takes eight successful GET and HEAD pipelines per writer at exactly 100 fields and 65,536 bytes. It replays their unmodified response bytes to all three clients on port 18093. The requests use the same methods and the clients’ numbered test targets.

```sh
python -m tests.library.response_limits --replay-clients
```

The [field tests](response_fields.py) vary the name and value lengths independently. `/pair/8190/0000` asks for an 8,190-byte name and an empty value. The comparison includes the space after the colon. `/name/...` exercises three spellings of each reserved name and an allowed neighbor prefixed with `X-`. The short run has 108 cases per writer. The full run has 8,285, including [every allocation at the exact limit](../../spec/RESPONSE-FIELDS.md#how-many-bytes-fit). Every accepted response must leave an intact successor. Rejection requires one empty 500 and EOF.

```sh
python -m tests.library.response_fields
python -m tests.library.response_fields --all-splits
```

## Optional response trailers

Use the handler test programs above. The [trailer checks](response_trailers.py) ask for empty and nonempty content with different TE and Connection fields. Every final status from 200 to 599 appears. The checks also vary the total length of declared names, field counts, trailer bytes and chunk sizes. See [the wire examples](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

```sh
python -m tests.library.response_trailers
```

Expect 502 chunked responses, 92 fixed-length or bodyless responses and 382 refusals per library. Each accepted pipeline must leave the next response intact. Each refusal must yield one empty 500 and close, including when the peer omitted the TE offer.

For the [declaration check](../../spec/DECLARATIONS.md), the handler uses an integer from 0 to 255 to construct one character inside a trailer name. This keeps the request valid even when the proposed name is invalid. The first command below verifies the expected alphabet against Lean. The second rebuilds isolated C# and Blood writers with a semicolon between names and requires the exact declaration mismatch after validating the rest of the stream.

```sh
python evidence/check-outbound.py
python evidence/check-trailer-separator.py
```

### Native Rattle separator control

The [current helper](../../src/rattle/declaration/src/lib.rt) checks the separator before the executable can be published. After the native build, run `python evidence/check-native-grant.py --declaration` to repeat the three negative controls.

To reproduce the earlier gap, build an isolated copy of the [original writer](https://github.com/davidfowl/wirelab/blob/95757b2/src/rattle/src/lib.rs). This command uses the provisioned workspace layout. It leaves the original module and positive test executables unchanged. The native build can require substantial space for its own Bazel cache.

```sh
source env.sh
tmp=$(mktemp -d)
mkdir "$tmp/repo"
ln -s "$(realpath ../.tools)" "$tmp/.tools"
git archive 95757b2 src/rattle | tar -x -C "$tmp/repo"
module="$tmp/repo/src/rattle"
sed -i 's/declaration.extend_from_slice(b", ")/declaration.extend_from_slice(b"; ")/' "$module/src/lib.rs"
(cd "$module" && bazel --output_user_root="$tmp/bazel" --batch build :handler_checks)
python evidence/check-trailer-separator.py --rattle "$module/bazel-bin/handler_checks"
```

The checker compares the supplied executable with its adjacent verdict before running the one-name and two-name cases. A failed build, timeout or unrelated wire mismatch fails the experiment. The expected observation is the single wrong separator in the declaration with all other checks passing.

## Follow the examples in the specification

[boundaries.py](boundaries.py) runs the [illustrated chunk and trailer example](../../spec). [deadlines.py](deadlines.py) checks that progress midway through a header or body does not restart its clock. It also sends one byte a second and requires a cutoff after about 30 s, and uploads at 80 KiB a second for 35 s and [requires the echo](../../spec/TEARDOWN.md#how-long-may-an-upload-take). Both commands accept a subset of the same language names as consumers.py.

```sh
python -m tests.library.boundaries
python -m tests.library.deadlines
```

## C# response ownership

[ResponseWriterChecks.cs](csharp/ResponseWriterChecks.cs) checks callback counts, UTF-8 size, trailer framing, HEAD and pipelined successors. [WriteLifetime.cs](csharp/WriteLifetime.cs) suspends individual writes and injects failures and cancellation. The [consumer tests](consumers.py) also send an 8 MiB plus three byte binary echo followed by HEAD and GET to each library.

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll response-writer
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll write-lifetime
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll response-deadline
tests/library/blood/checks --response-writes
src/rattle/bazel-bin/handler_checks --server-write-budget
```

The [Rattle retry check](writer_retry/) follows a failed segment through
two more writes and a successful callback return. It checks the bytes,
transport calls, next request and outcome counters against the same
[rule in Vigil](../../spec/vigil/writer_retry.vigil).

## Retaining a C# request body

[BodyLifetime.cs](csharp/BodyLifetime.cs) sends two POST requests with different binary payloads on one connection. It retains the first body without copying, then checks those bytes in the second handler and after the connection completes. A 4 KiB read window forces refills. The allocation counter includes parsing, handling and writing both 204 responses. Setup and warmup are outside the measurement.

```sh
dotnet build tests/library/csharp -c Release
DOTNET_TieredCompilation=0 dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll body-lifetime
```

## Server Early Hints

The [C# origin](../../spec/EARLY-HINTS.md) sends two 103s before the final status. The TCP test holds back work on the next response until the preceding head arrives.

The same test takes library names. With `csharp blood rattle` it runs the gated GET, HEAD and POST exchange and an HTTP/1.0 request against each, and requires the same bytes from all three apart from the date. For Blood and Rattle it also runs the [fault cases](../server/hints/run.py) over a socket: bad or oversized hints, the count limit, a failed flush, HTTP/1.0 with two slots and with one, and for Rattle reuse and the shared write budget. The closing 500 differs only in its reason phrase, which Blood leaves empty. Build `tests/server/hints/blood/hints` and `src/rattle/bazel-bin/handler_checks` first. `RUST_CHECKS=/path/to/handler` with the name `rust` runs a rustc build of the Rattle host. [check-rattle-hints.py](../../evidence/check-rattle-hints.py) checks that the test fails on six altered Rattle builds.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll early-hints
python -m tests.library.early_hints
python evidence/check-early-hints.py
python -m tests.library.early_hints blood rattle
python evidence/check-rattle-hints.py
lean lean/EarlyHints.lean
```

## Replying during an upload

One [wire test](duplex.py) runs the same cases against a duplex host in each library: [C#](csharp/DuplexHost.cs), [Blood](blood/duplex.blood) and [Rattle](../../src/rattle/checks/duplex.rs). It requires the same bytes from all three apart from the date. Each acknowledged record must arrive before the client sends the next one. The other cases cover a head sent before any upload, a held last byte of the trailer section, reuse and close, a producer that stops reading or fails, a truncated and a malformed upload, HEAD, 204, a hint and a buffered handler, HTTP/1.0, a second client, and a stalled, slow or unread exchange at the body and at the write deadline.

[A second test](cut_replies.py) uses all three Linux hosts. Blood enables the [host-supplied reset](../../src/blood/#resetting-an-abandoned-reply). It stops reading, waits until the server gives up at the write deadline or at the end of a stop, and requires that the kernel then holds nothing of the reply. A complete reply that is read late must still arrive. [A third](live_cut.py) asks the same of the [live examples](../../examples/live) with an endless event stream, and [a fourth](store_cut.py) of the stores with one large reply at the default write deadline.

Two differences are written into the test as expected values. Only Rattle puts a reason phrase on the closing 500. Blood refuses a hint combined with duplex before any 103, because its handler sets both on one response.

[check-rattle-duplex.py](../../evidence/check-rattle-duplex.py) checks that the test fails on sixteen altered Rattle builds. The build that ignores whether the upload was finished still passes every case with a complete upload. The altered builds use rustc.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood build -o checks)
python -m tests.library.duplex csharp blood rattle
python evidence/check-rattle-duplex.py
python evidence/check-rattle-duplex-rule.py
```

Rattle also runs the cases with default deadlines on a transport that sends nothing before a flush, and one reply that is finished and one that is cut off during a graceful stop. The [Lean check](../../evidence/check-rattle-duplex-rule.py) compares Rattle's native completion contract with the shared rule.

## Request cancellation at completion

Run `python evidence/check-read-publication.py` after building verification/inspect in Release to [cancel during destination access](../../spec/READ-PUBLICATION.md). The check compares the returned count with the bytes actually delivered. It also tries a build that rechecks cancellation after the copy.

[RequestDeadlineChecks.cs](csharp/RequestDeadlineChecks.cs) pauses the second transport read, cancels the connection and then returns valid bytes. A pipelined successor is already in that same read. The handler cannot rely on another socket operation to detect cancellation.

| Second read completes | Buffered handler | Handler pulling the body |
|---|---|---|
| Fixed-length body | Never entered | Destination unchanged |
| Chunk data | Never entered | Destination unchanged |
| Final trailer delimiter | Never entered | Prior bytes remain, trailers unavailable |

The six cancelled cases also require one cancellation outcome, zero writes and no successor. Six live controls dispatch both requests in order. [The driver](../../evidence/check-request-deadline.py) checks the compiled library, then rebuilds twice. Omitting either post-read check must fail its Lean theorem and precisely the three cancelled cases in its column. See [the rule and assumptions](../../spec/TEARDOWN.md#what-if-a-cancelled-read-returns-bytes).

```sh
source env.sh
dotnet build verification/inspect -c Release
python evidence/check-request-deadline.py
```

## Streaming responses

```sh
source env.sh
dotnet build tests/library/csharp -c Release
dotnet build verification/inspect -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll async-response
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :handler_checks)
python evidence/check-stream-length.py
python evidence/check-native-grant.py --outbound
python evidence/check-rattle-borrow.py
python conformance/run.py stream -- tests/library/blood/checks
python conformance/run.py stream -- src/rattle/bazel-bin/handler_checks
python conformance/run.py stream -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll
```

[Deterministic checks](csharp/AsyncResponseChecks.cs) pause the second transport call, attempt an overlapping write, abandon a pending operation, cancel, and try a retained writer after the producer has returned. They also check short and oversized producers, empty writes, HEAD and negotiated trailers. The [independent observer](../../conformance) checks eleven wire outcomes on each public library. The [Blood](blood/main.blood) and [native Rattle](../../src/rattle/checks/handler.rs) producers include a deliberate retry after a rejected write. [Why that matters](../../spec/OUTBOUND.md#can-a-failed-writer-recover).

## Client switch failures

After building the public probes, run these commands from the repository root. Each client sees [874 cases](../../conformance#fail-a-client-switch). The adapter records which bytes crossed the transport and when the connection was released.

```sh
python conformance/switch_failure.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --switch-failure
python conformance/switch_failure.py -- tests/library/blood/checks --switch-failure
python conformance/switch_failure.py -- src/rattle/bazel-bin/handler_checks --switch-failure
python evidence/check-switch-deadline.py
python evidence/check-blood-handoff.py
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```

The [deadline experiment](../../spec/SWITCH-FAILURE.md) requires Blood and Lean. It runs 48 more schedules with a virtual clock and rebuilds a copy with a changed comparison. The TLC command takes the path to your local jar.

## Retirement in C#

Run `dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll retirement` to check [the primary outcome and transport ownership](../../spec/RETIREMENT.md). The 33 local checks cover synchronous and asynchronous cleanup faults, late completion at four points in four client operations and explicit disposal with and without a protocol switch.

## Blocked pipeline writes

After building the three library check programs on Linux, run from the repository root.

```sh
python -m tests.library.pipeline_pressure --repeat 10 > pressure.jsonl
```

Each round exercises stopped, slow and resumed TCP readers in all three clients, plus C# cancellation from the caller. The [observer](../../conformance#exercise-a-blocked-tcp-write) checks unsent bytes, the old request prefix and the next request on the wire. Compare `heads_visible` when a fresh request arrives with `heads_received` at EOF in a stopped trial. [Why the two counts can differ](../../spec/DELAYED-DELIVERY.md).

## One request body budget for several C# servers

Build `tests/library/csharp` in Release mode. Run
`python -m tests.library.body_budget ".NET 11"` for the same nine
[multi-port checks](../server/admission/budget_adapter/) as Blood and
native Rattle. The [C# adapter](csharp/BodyBudgetProbe.cs) gives two
listeners, two hosts and a streaming listener the same budget. Two more
listeners keep separate counters. The dedicated suite below also covers
ownership after callbacks outlive their deadlines.

Run `python evidence/check-body-budget.py`. The [checks](csharp/BodyBudgetChecks.cs) give one four-byte budget to two listeners, two hosted connections and one of each. A two-byte upload on the first server must make a chunked upload on the second fail with 503. A bodyless request and another two-byte upload must still pass. The charge must return after a reply, an abort and a listener that gives up on a stuck upload. Then 400 uploads compete for seven bytes across four listeners, while the handlers count the bytes they hold themselves. A handler and a response producer each ignore their deadline while holding a three-byte body. The peer sees the connection end, the budget must stay charged until the code returns, and a bodyless request must still pass.

The last eight checks force both orders of completion. In six, the host cancels the exchange while a handler or response producer still holds the upload. The application reads the body again, then returns, faults or observes cancellation. The balance must go from one byte to four exactly when that task finishes. No new response bytes may appear. In two more, the producer returns first and the transport pauses the terminal chunk. The exchange still owns the reservation until the write succeeds or observes cancellation.

Seven altered builds must each fail with the message their change should cause. They give each server its own budget, lose a charge, return it twice, forget a running handler, forget a running Early Hints continuation, forget a running producer and decide on an old balance. The last one relies on scheduling, helped by a delay added to that build. Passing samples cannot prove every interleaving. The model in [Admission.tla](../../tla/Admission.tla) covers the abstract counter.

### Upload credit across restarts

The [listener test](csharp/GenerationCreditChecks.cs) restarts on the same
host-owned socket with one 512 KiB budget. Eight concurrent 64 KiB uploads
fill it. Their handlers ignore cancellation and keep their bodies past the
150 ms grace period. The host must report `TimedOut`, cancel every token
and close all eight sockets without a reply.

Each replacement must refuse another upload with 503 before sending 100
Continue and still serve a health GET. Only then do the old handlers check
all their bytes and return. Every generation and slot has its own byte
pattern. After 16 expiries a final wave must receive all eight replies and
the listener must report `Drained`. Each generation has a ten-second test
watchdog. The check runs in `listener-stop`. To save and judge its marks
separately, run from the repository root with Vigil built

```sh
dotnet build tests/library/csharp -c Release
dll=tests/library/csharp/bin/Release/net11.0/Checks.dll
dotnet "$dll" generation-credit > /tmp/generation_credit.trace
vigil/bin/vigil judge spec/vigil/generation_credit.vigil /tmp/generation_credit.trace --unit ms
```

[The recorded run](../../spec/vigil/traces/generation_credit.trace) used
SDK 11.0.101 and server sources at [49c83c87](https://github.com/davidfowl/wirelab/tree/49c83c87/src/csharp).
Ticks order observations. They do not measure elapsed time or process memory.

**What did the older tests miss?** In a disposable copy of
[Server.cs](../../src/csharp/Server.cs), change
`reservation.Release(PendingApplication)` to
`reservation.Release(draining.IsCancellationRequested ? null : PendingApplication)`.
Rebuild and run both `body-budget` and `generation-credit` on that copy.
All 18 budget checks passed the altered build. The new check failed at
the first expiry with 524,288 bytes free while every handler still held its body.

## One request body budget for several Blood servers

Build the Blood test program, then run `python -m tests.library.body_budget Blood`. The [driver](body_budget.py) starts [six servers in one process](blood/body_budget.blood). Four share four bytes and two keep their own. It follows the C# schedules above, and also checks that a streaming body takes no charge. It does not cover a handler that outlives its deadline, because Blood runs the handler on the connection's own worker.

## Running the same checks on native Rattle

Build `:handler_checks` and run `python -m tests.library.body_budget "Native Rattle"`. The [Rattle adapter](../../src/rattle/checks/body_budget.rs) adds a seventh port for streaming, which Rattle chooses when the listener starts. It shares the same budget. Run `python -m tests.library.body_budget` to exercise all three libraries.

All three adapters start a second group with a shared seven-byte budget. Two three-byte uploads on one listener must receive 100 Continue, exceeding the configured private limit of four. With one byte free, a hosted two-byte upload must receive 503 while a three-byte streaming upload still completes. Both stalled requests then abort and all seven bytes must return.

One three-byte upload must raise the peak of bytes held by handlers from zero to three. After 400 competing uploads, the reported peak must be between three and seven. The server reserves capacity before a handler receives any bytes, so the driver checks reservations separately.

`python evidence/check-blood-body-budget.py` changes the library six ways and separately makes the probe report a constant zero peak. Each build must fail for the predicted reason. `python evidence/check-rattle-body-budget.py` rebuilds the native library with one private counter per server. The first cross-listener refusal must turn into a grant.

## Memory after a large Blood upload

`python evidence/check-retained-body.py` sends 16 MiB on each of 8 and then 40 connections, one upload at a time, and leaves them open. Each connection may keep at most 1 MiB. It then removes the reservation from a temporary copy, which must break the limit. The recorded run kept 205 KiB with it and 15,581 KiB without. Linux and glibc only.

## C# slots after an unexpected error

Run `dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll accept-retry` to check that [a refused timer costs no slot](../../spec/WORKER-RECOVERY.md#what-if-the-wait-before-a-retry-fails). It needs Linux. `python evidence/check-accept-retry.py` requires three altered builds to fail it.

Run `python evidence/check-slot-loss.py` with the pinned .NET 11 SDK. The [driver](../../evidence/check-slot-loss.py) builds isolated copies of [the listener probe](csharp/SlotProbe.cs) and runs two schedules.

1. The unmodified library runs with four slots and a 12 MiB heap. Ten bursts each send four 4 MiB uploads. More than four `OutOfMemoryException` reports must occur. After each burst, four new clients each get a reply, then each gets a second reply on its original connection.
2. A temporary build throws `InvalidOperationException` after decoding an upload and before calling the handler. A handler exception would normally produce a 500. A custom stream passed to `ServeConnectionAsync` would bypass the listener. The injection exercises the listener itself without depending on a particular allocation failure.

Three peers hold three bytes each after 100 Continue. The shared budget is 12 bytes. Only the fourth slot can take the next upload. Eight requests alternate fixed and chunked framing, each with a different ID. Repeat with a reporter that throws after recording the event.

| Observation | Free bytes | What it checks |
|---|---:|---|
| The fourth upload fails | 0 | It actually held a reservation |
| The reporter runs | 3 | The failed exchange released its bytes before reporting |
| A fresh peer reads the listener state | 3 | The slot returned to service, with one report and one transport failure per ID |
| All four peers finish healthy uploads and send another request | 12 | The original three remained usable and the whole budget returned |

Two altered listeners lose a slot, one on the original exception and one on the reporter exception. The queued request times out while all three held uploads can still finish. Two more changes delay the refund or repeat a notification. The [TLC model](../../tla/README.md#can-a-reporter-cost-a-listener-slot) explains why checking only the final balance misses a late refund.

## Blood worker threads

`python evidence/check-blood-threads.py` lowers the real process limit. With 64 processes allowed, ten workers must start and serve ten open connections at once, and eleven must be refused. The same holds for 36 and 37 under a limit of 200, and for the default of eight under 52 and 48. The graceful listener must also act on a stop while every worker is busy. Two altered builds accept eleven workers and must be caught. Linux only.

## Late body reads in Blood

A body read can start in time and succeed after the deadline, or after the host cancels the task. Run `python evidence/check-late-read.py` to check that its result is discarded.

The [36 schedules](blood/late_reads.blood) cover a buffered handler, a streaming read and a drain, each with fixed and chunked bodies. The body arrives in one read or with its last byte held back. The last read finishes one tick before the deadline, exactly on it, or cancelled. Time is virtual and moves only inside that read. Bytes published by an earlier read stay published, a refused read leaves the caller's buffer empty, and a buffered handler never runs. Each schedule also checks the reported outcome.

The script then builds the library six more times. Each build drops one of the three checks, ignores either cancellation or the clock, or accepts a read exactly on the deadline. All six must fail these schedules.

## Uploads that earn time

A body gets [one more second for every 64 KiB of content received](../../spec/TEARDOWN.md#how-long-may-an-upload-take). Each script first checks the library as it is, then requires every altered build to fail.

```sh
python evidence/check-simulation.py
python evidence/check-blood-body-rate.py
python evidence/check-rattle-body-rate.py
```

The [Blood](blood/body_rate.blood) and [Rattle](rattle/body_rate.rs) schedules are the same 60, so a difference between the two shows. They put the end of an upload one tick before the moved deadline and exactly on it, for a buffered handler, a streaming read and a drain, each with fixed and chunked bodies. The Blood set adds four duplex replies. The C# cases are in the [simulation](csharp/SimulationChecks.cs). Rattle needs the native build of `:handler_checks`.

## Late body reads in native Rattle

The [native fixture](rattle/README.md) moves time during a successful read that also delivers the next request. It observes buffered dispatch, individual reads and draining. The [driver](../../evidence/check-rattle-read.py) first checks the actual sample placement, then substitutes the pre-read observation in a temporary build. Both native verdicts must build. Only the altered one may expose late data.

## How did each exchange end?

The [C# outcome checks](csharp/MetricsChecks.cs) end one connection in each way the server can and compare every counter with an exact expected total. A missing count, a second count and a wrong category all fail.

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll metrics
python evidence/check-stop-window.py
```

The [RC6 adapters](../../evidence/server_build/1b9c934e/outcomes/) ran
these exchange checks separately from the listener traces. The C#
`metrics` command counts 68 schedules. Of these, 29 control the clock
while a write is blocked and 39 use loopback sockets. They include an
application that throws an `IOException` without touching the connection,
a producer that fails after its deadline has already passed, and a stop
with an idle peer, a partial head and a stuck handler.

We made 15 separate changes to the implementation, such as counting the 503 as a rejection or keeping the previous phase after a deadline moves on. The original checks caught 14. The survivor counted a host stop after a complete head as a rejection.

[Two more schedules](../../evidence/check-stop-window.py) stop the listener immediately before or after it reads the [admission flag](../../spec/SHUTDOWN.md#where-the-rfc-ends). Before the read we expect silence, zero handler calls and one cancellation. After it we expect one call, one completion and a complete 200 response with `Connection: close`, the two-byte body and EOF. Removing cancellation accounting fails the first check. Reading the flag twice, as the server originally did, fails the second. The driver inserts a callback in temporary builds only. It exercises these two orders without proving all possible interleavings.

[outcomes.py](outcomes.py) checks Blood from outside the process. The [adapter](blood/outcomes.blood) prints each outcome as the server reports it, and a request after every case exposes an extra or missing one.

```sh
(cd tests/library/blood && blood build -o checks)
python -m tests.library.outcomes
tests/library/blood/checks --response-writes
```

The observer runs 76 schedules, including resets in every phase,
callbacks that ignore a failed read or write and callbacks that finish
after their deadline. The separate [response-write command](blood/response_writes.blood)
checks 32 write schedules, eight producer deadlines and two cancellations
on a virtual clock. We altered the implementation in 20 ways and the two
commands caught them all.

The [Rattle adapter](../../src/rattle/checks/outcomes.rs) runs the same
[observer](outcomes.py) in two modes. The streaming server has 85 schedules
and the buffered server has 74. Only the buffered server can exhaust a body
reservation. Only the streaming server has a reader callback. The adapter
prints every event and, after shutdown, the library's ten totals including
zeros. The observer compares the event order on a single worker and accepts
unordered reports from simultaneous shutdown. It requires exact totals in
both modes and rejects extra lines.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -m tests.library.outcomes "Native Rattle"
python evidence/check-rattle-outcomes.py --build-control
src/rattle/bazel-bin/handler_checks --server-write-budget
```

The [control](../../evidence/check-rattle-outcomes.py) introduces three
independent faults in one temporary build. First it labels an overload
as a normal completion while still returning HTTP 503. Then a separate
schedule sends one byte and closes its write side. The rejection event
is correct, but the library counter advances twice. Checking only the
wire misses both. Checking only the event stream misses the second.

The third fault blames the application for a switch prevented by shutdown.
We hold an Upgrade handler until the host has requested stop. A valid
decision counts as `Cancelled`. Returning the same owner with status 200
instead of 101 counts as `ApplicationFailed`. Both cases require a 500,
EOF and no call to the owner. We run both cases in each handler mode.

[Five custom transport cases](../../src/rattle/checks/server_handoff.rs)
check each of the ten counters. The owner swallows an early host timeout,
a flush error or a zero write. All three count as transport failures. An
interrupted write that succeeds on retry counts as completion. Failure
seven bytes into an error reply preserves the rejection.

We ran [the adapter at 53ed84e](https://github.com/davidfowl/wirelab/tree/53ed84e/src/rattle/checks)
against the public library and the same library with all three faults.
Both binaries matched their native verdicts. All 124 schedules passed on
the original. Each control failed for the expected reason. We replayed the
audited Bazel actions using previously built, unchanged dependencies.
The native checks cover the library contracts. The tests establish which
outcomes we saw on these schedules. The contracts do not prove those counts.

| Handler build | SHA-256 in that run |
|---|---|
| Original | `65026581c55fee47a9077dd53aaab0287d7d043ee4207afddc6d035179cb05ab` |
| Three faults | `dc88e914a706f99a8f142c4184ca2e6ce3ba3f9b45154c877c42f0d4233417f8` |

An earlier run with concurrent builds saw EOF on the follow-up GET after an
idle timeout. The [observer](outcomes.py) now reports the time from the
start of the connection attempt to each client operation on failure. Holding
the client for 850 ms before sending reproduced an empty reply under the
300 ms budget. The [original failure](https://github.com/davidfowl/wirelab/issues/100)
has no timestamps and remains unexplained. We kept the same deadlines,
required the same reply and added no retries.

The [merged server sources](https://github.com/davidfowl/wirelab/tree/3b00d15/src/rattle)
produced handler verdict `4f8ad5d930509a34fff15e45c66e6ca5bb9675189017eb961b24f5d303376bb8`.
In an isolated run the 124 schedules and five transport checks passed. Both
modes also passed ten repetitions of the idle case followed by a fresh GET.
We reused the three-fault control above. The separate [busy-client and
pressure observations](https://github.com/davidfowl/wirelab/issues/103) remain open.

## Why did the next GET have no reply?

An idle connection times out. The client opens a fresh connection, sends a GET
and expects 200. In [#100](https://github.com/davidfowl/wirelab/issues/100)
the client saw EOF instead. No clock samples or server outcomes survive from
that run. A later success cannot explain it.

The [Linux x86-64 trace](head_timeline.py) matches the client's local port
to an accept in one worker. It stops at write shutdown because later reads
discard data during teardown. This also avoids confusing the idle socket
with a second socket that reused its descriptor.

| What happened? | What distinguishes it? |
|---|---|
| Prompt GET after idle EOF | A new accept, a complete GET, a write and one completion. The client checks the 200 and its body. |
| Early retirement control | A deliberate 30 ms budget closes the connection before the client sends within the normal 300 ms window. |
| Delayed client | The 300 ms idle timeout elapses before the GET is sent. No request began. |
| Late read return | The client sent promptly. We delay the worker's return from a successful read. It reports a header timeout without sending a response. |
| Failed write | The server read the GET and attempted a response. The write returned EPIPE. |
| Failed idle read | A completed request followed by EIO must not start a second handler. |
| Interrupted idle read | Retry with less time remaining. The second GET succeeds. |
| Stalled upload | An early EAGAIN is a transport failure for a handler reading the body. The buffered reader can release its worker and await the body deadline. |

The tracer prints milliseconds relative to accept completion. The client
can send before accept. It uses wall-clock timestamps and the requested
socket timeout to check ordering. System calls are timestamped at entry,
with accept and read errors adjusted by the recorded duration. The FIN
marker means the server requested write shutdown. It cannot date a packet
on the wire. The actual server uses a monotonic clock. The observer does
not directly see the post-read sample. [Proof and limitations](../../evidence/REFILL.md#does-the-listener-use-the-checked-read).

A socket keeps its timeout when another worker takes the connection, so
that worker need not set it again
([#367](https://github.com/davidfowl/wirelab/issues/367)). The trace follows
the timeout that the socket really has. A new request must not start with one
that a body or a shortened wait left behind.

```sh
source env.sh
python evidence/check-head-timeline.py
python -B -m unittest tests.library.test_head_timeline
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -m tests.library.head_timeline --json /tmp/http11-head-timeline.json
```

The [scripted tests](rattle/first_byte.rs) use a Rust compatibility build
with a real listener slot on fresh and reused sessions. They check the
unread input, handler calls, replies and all ten outcome counters. Nine
temporary builds change one rule each, for example retaining a stale
interruption or renewing the deadline when the connection moves to another
worker. Each must fail its own named tests.

### Why did a successful GET lose its second timeout call?

The [#348](https://github.com/davidfowl/wirelab/issues/348) prompt failed
twice at `050fed0e`. The old observer failed again on the current native
handler. All three traces ended with `write → Completed → EOF → FIN`.
The observer expected another `armed` before EOF. That event records a
successful `setsockopt(SO_RCVTIMEO)`. It only has to happen when the
session needs to install a different wait or has lost track of the last one.

Since [182cc1e8](https://github.com/davidfowl/wirelab/commit/182cc1e8),
[the session](../../src/rattle/src/lib.rs#L1197-L1204) can carry the
[receive timeout](../../src/rattle/src/lib.rs#L1512-L1521) through a
completed bodyless GET. [Phase::input](../../src/rattle/src/phase.rs#L148-L179)
compares that value with the next wait. Each new head gets its own 300 ms
deadline in the prompt case. The 100 ms probe limits one blocking read.

| Next event | What the observer requires |
|---|---|
| A new connection | Install a receive timeout before the first blocking read. |
| A completed GET in the same session | The effective probe must be 100 ms. An earlier short wait needs replacement. Reinstalling 100 ms also passes. |
| An interruption | The retry can keep or shorten the previous wait. Measure the injected delay from read entry to the next arm or retry read. |
| A worker handoff | The next session must set the timer explicitly. A resumed wait may have less than 100 ms left. |
| An incomplete buffered upload | Check its own body wait or [immediate handoff](../../src/rattle/src/room.rs#L517-L531). Only a read marked `INJECTED` that ends before its requested wait can witness the early timeout. |

At `80fac573` the independent replay stopped twice after 14 cases.
With no spare worker the buffered upload went straight to epoll. The
new one-worker control makes this path repeatable. Require handoff in
less than 150 ms, at least 300 ms from read entry to the timeout report,
and at least 299 ms from the first handoff. A late handoff can make this
last check inconclusive. The normal three-worker case still checks the
socket wait whenever it occurs.

At [b538667d](https://github.com/davidfowl/wirelab/commit/b538667d) all
23 native schedules passed on Linux x86-64 with strace 6.13. Times below
are ms after accept for the buffered handler. The early error and actual
socket timeout both led to BodyTimeout. Only the read trace tells them apart.

| Workers | Body timer installed | EAGAIN | First body handoff | BodyTimeout |
|---:|---:|---:|---:|---:|
| 3 | 0.49 | 100.79 | 100.87 | 301.16 |
| 2 | 0.69 | 0.83 injected | 0.86 | 302.42 |
| 1 | — | — | 1.15 | 301.85 |

The [native build helper](../../evidence/rattle_probe.py) ran the library
and handler actions with cached dependencies. All 143 Rattle command
lines and action environments matched a fresh Bazel query. The handler
matched its verdict, SHA-256
`e72498a77031d4be390e4f1817de6cbe523f4faeb77f2058f31d257749c7b686`.
The original report used a different binary. To reproduce the negative
control, in a disposable copy of `phase.rs` replace
`let wait = left.min(self.patience);` with
`let wait = left.min(if self.armed == 0 { self.patience } else { self.patience / 2 });`.
Rebuild and run the prompt in both modes. Both rejected the 50 ms arm
after completion on native verdict
`b4622b4fe03e922a28c5aaa420f948a4d1391be35406b98cbd5148ae02706089`.

Reviewer `admission_gap_reviewer` repeated all 23 schedules, the
[nine timer tests](test_head_timeline.py) and both negative controls
from a separate source archive using the same binaries. The trace
cannot expose the server's internal clock, distinguish waits rounded
to the same microsecond, or explain the unrecorded EOF in #100.
The earlier results below refer to their original revisions.

All 18 native schedules passed at `a5a258c` with handler SHA-256
`e5faba222e2c87736cd7e833f4e1202a9bd8e33655b1dd9d0b7f001c9c4d4341`.
In buffered mode the body timer was armed at 1.45 ms. EAGAIN at 312.76 ms
led to BodyTimeout at 315.03 ms. In the controlled early return the timer
was armed at 5.56 ms. EAGAIN at 6.30 ms led to TransportFailed at 6.57 ms.
These are two possible outcomes for the same partial upload. An earlier
[unexpected TransportFailed at `66de9e1`](https://github.com/davidfowl/wirelab/issues/111)
has no timing or error trace to identify the cause.
