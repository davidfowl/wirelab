# Bring your own HTTP/1.1 server or client

Take one rule from the specification, make it observable at the application boundary, and run it against your own implementation. The [wire cases](cases.json) need Python 3.10+ and a loopback TCP adapter. The [Lean contracts](../lean/StreamLength.lean) and [TLA+ model](../tla/Reuse.tla) run separately. None of these steps imports the project's server or client code.

For a selector you can already call, [check all 48 framing decisions](#check-a-framing-decision-before-opening-a-socket) with Lean before you have a working transport.

This is a starter suite. It checks 71 behaviors across eleven network profiles. [Request bodies](#stream-a-request-into-a-handler), [source cursor](#how-far-can-a-client-read-from-an-upload), [download](#stream-a-reply), [reader](#control-the-last-read), [client handoff](#transfer-a-client-connection) and [server handoff](#transfer-a-server-connection) checks run separately. It does not certify general HTTP conformance or establish production readiness.

## Start a new server

If you unpacked the kit, open this [reading list on GitHub](https://github.com/davidfowl/wirelab/tree/main/conformance#start-a-new-server)
for the design notes and examples outside the archive.

Read these first, in this order. The first four are rules. The others show
what goes wrong when clients are slow or many. Skip the evidence and the
history until you need them.

1. [What a strict server refuses](../spec/FRAMING.md#what-about-values-that-almost-parse), then [request lines](../spec/START-LINES.md) and [targets](../spec/TARGETS.md).
2. [Limits on a head and on trailers](../spec/SECTIONS.md).
3. [Where the RFCs leave a choice](../spec/DECISIONS.md), and [what we leave out](../spec/NOT-SUPPORTED.md). These are our choices. Yours may differ.
4. [Refuse at the bad byte, then close in stages](../spec/TEARDOWN.md).
5. [Who waits for a quiet connection](../spec/CONNECTIONS.md), with [slow.vigil](../vigil/models/slow.vigil) and [ninth.vigil](../vigil/models/ninth.vigil).
6. [Take the whole charge for an upload at once](../vigil/models/credit.vigil). Uploads that each hold a part wait for one another.

Run `server` and `storage` first. Once your server can stop, run
[`shutdown`](#graceful-shutdown-adapter) and the
[listener check](#check-listener-reporting-in-a-new-implementation).
The first observes what clients receive. The second checks what operators
would see when a handler fails or shutdown times out.

Keep a separate load test. In [our trial with two new servers](https://github.com/davidfowl/wirelab/tree/main/comparison/next_server)
both passed `server` and `storage` on their first try. Their own load tests found the
mistakes that were left.

## Does your client speak TLS?

[The TLS kit](tls) has 43 servers for it: bad certificates, old versions, slow handshakes and cut connections.

## 1. Choose a profile

From the root of the repository or extracted kit, replace the executable after `--` with your own program and any fixed arguments. Run the observer controls first.

```sh
python conformance/test_runner.py
python conformance/run.py server -- ./my-echo-server
python conformance/run.py storage -- ./my-echo-server
python conformance/run.py stream -- ./my-streaming-server
python conformance/writer_pressure.py -- ./my-soak-server
python conformance/run.py admission -- ./my-buffered-server
python conformance/run.py pressure -- ./my-store
python conformance/run.py shutdown -- ./my-lifecycle-adapter
python conformance/run.py client -- ./my-client
python conformance/run.py --port 0 client-api -- ./my-client '{port}'
python conformance/run.py --port 0 eof -- ./my-eof-adapter '{port}'
python conformance/run.py --port 0 duplex -- ./my-client '{port}'
python conformance/run.py --port 0 expect -- ./my-client '{port}'
```

The runner appends arguments, launches the adapter directly without a shell and confines the test traffic to IPv4 loopback. Only run adapters you trust. Output is one JSON object per case. A failed observation reports the case ID and exits nonzero. Capture stderr separately for adapter diagnostics. To isolate a failure, run

```sh
python conformance/run.py --case server.chunk-trailer-reuse server -- ./my-echo-server
```

### Adapt a server you did not write

[Go, Node, nginx and Kestrel](https://github.com/davidfowl/wirelab/tree/main/comparison/kit) run the server side of this kit through thin adapters. Start from the one closest to yours. Aim to run the first two profiles in an hour. Streaming, shutdown and application instrumentation are separate steps.

1. **Serve three operations.** `GET /`, `HEAD /` and `POST /echo` from the [server adapter](#server-adapter) table are enough for the `server` and `storage` profiles, 325 schedules. Take the port as the last argument.
2. **Leave HTTP to the library.** Do not catch its errors to make a reply match. A default error page is worth recording.
3. **Add routes for what your API can do.** Response writes give you `stream`. Request reads give you [`requestBody`](#stream-a-request-into-a-handler). A stop call gives you [`shutdown`](#graceful-shutdown-adapter), which is the most work. An in-memory PUT and GET gives you `pressure`.
4. **Compare before you judge.** `run.py` stops at the first mismatch. [compare.py](https://github.com/davidfowl/wirelab/blob/main/comparison/kit/compare.py) runs everything and separates a different error page from a different decision. Add your commands to its `servers.json`.
5. **Explain the first difference on each schedule.** Classify it as RFC permission, a stricter local rule or a finding. Reproduce a finding without the kit before you report it.

For a first run, have the adapter take a port, bind to `127.0.0.1` and serve until terminated. Replace `./my-server` with your executable and any fixed arguments. The runner appends a fresh port on each invocation, or puts it where you write `{port}`.

```sh
python conformance/run.py server ./my-server
python conformance/run.py storage ./my-server
```

Skip a profile when your server has no such feature, and say why. [Known gaps](https://github.com/davidfowl/wirelab/tree/main/comparison/kit#what-the-kit-asks-that-these-servers-cannot-give) lists what the kit asks that production servers cannot give.

### Can the client wait for 100 Continue?

Run this additional [echo and reuse check](continue_pipeline.py) with an
adapter that takes a loopback port as its last argument. Select the
expected application before testing. These 48 schedules are separate
from the eleven profiles.

```sh
python conformance/continue_pipeline.py hello -- ./my-server
python conformance/continue_pipeline.py fixture -- ./my-health-server
```

Both applications accept a nonempty `POST /echo` and return 200 with
the exact three bytes `a\x00b`. The next request on the same connection
is `GET /health` with `Connection: close`. With `hello`, expect 404 and
`Not found`. With `fixture`, expect 200 and `ok\n`. Both final responses
use Content-Length. Expect the close indication on the second response
and then EOF. These are application choices.

| Client action | Fixed | Chunked |
|---|---:|---:|
| Send both requests in one write | 1 | 1 |
| Split the upload at each encoded body boundary, including both ends | 4 | 19 |
| Send only the head, wait for a complete 100, then split as above | 4 | 19 |

The client queues the GET with the end of the upload. Write boundaries
do not guarantee particular TCP reads. The adapter always accepts this
echo and sends exactly one interim response when asked. This narrow
profile excludes early final refusals, 103 hints and clients that stop
waiting. See [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
and [RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2).

The [two-party model](../tla/ContinuePipeline.md) explains why a correct
response sequence alone cannot establish when a client sent its body.
`python conformance/test_runner.py` checks the observer with missing,
partial and duplicate grants. The `--tlc` run also replays the waiting
cycle against a scripted reader. A timeout on a real connection cannot
by itself identify the cause.

### Run just the public servers

After building the [public adapters](../tests/library), select the server candidates by name. The same command accepts names from a different manifest.

```sh
python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle" > servers.json
```

Every named candidate must provide server, storage, stream, admission, pressure and shutdown profiles, plus request body and server handoff probes. A missing candidate or adapter fails before launch. The JSON report keeps excluded client capabilities marked untested. The [controlled write checks](../spec/TEARDOWN.md#what-if-the-last-write-succeeds-too-late) run separately because they require control of the local transport.

### Run the C17 server

The [C port](../src/c/README.md#progress-on-issue-333) has a server-only
[manifest](c17.json). From the WireLab checkout, run
`src/c/suite.sh > c17-results.json`. This links the public archive and
selects C17 with the same required profiles and probes. To rerun against
the binaries already built, use

```sh
python tools/netns.py python conformance/suite.py conformance/c17.json --servers-only C17
```

The initial C run covered 374 network schedules, 48 upload schedules
and 3,486 handoffs. The client entries remain untested by design. Report
them separately from server failures. The portable results do not cover
the [public regression and socket checks](../src/c/tests/listener_checks.py).

### Check listener reporting in a new implementation

After [graceful shutdown](#graceful-shutdown-adapter), check whether your
host can tell a failed request from a failed listener. This optional test
works from the extracted kit with Python 3.10+. Use a trusted program.
The [driver](../tests/library/outcomes.py) launches it on loopback once
per row and returns nonzero on a mismatch. The second command needs
a separate [Vigil](https://github.com/davidfowl/wirelab/tree/main/vigil) build.

```sh
python tests/library/outcomes.py --adapter ./my-server --outcomes > listener.trace
vigil judge spec/vigil/native_listeners.vigil listener.trace --unit ms
```

The runner appends ten arguments after the fixed command. They are port,
workers, grace, delayed-handler interval, head, body, write and handoff
timeouts, buffered body bytes and the literal `listener`. All times are in
milliseconds. Use one worker and bind to `127.0.0.1`. Write one flushed
line per event on stdout. Send diagnostics to stderr. Exit zero after the
last report, including the expected bind failure.

| Driver action | What the adapter must do |
| --- | --- |
| Port already occupied | Print `unbound`, then `listener 0 0 1`. No exchange started. |
| GET /invalid, then GET /ok | Have the handler return an invalid response. Report `ApplicationFailed`. Serve `200` with body `ok` on the second connection and report `Completed`. |
| GET /hold | Print `entered` at handler entry and wait for cancellation. Grace expires at 300 ms. Report `Cancelled` and close without a reply. |

On successful startup print `ready`. Print exchange outcomes as they
happen. On `stop` from stdin, request graceful shutdown. After all exchanges
end, print `stopped Drained` or `stopped TimedOut`. Print one
`total NAME COUNT` line per entry in the driver's `OUTCOMES` tuple, including
zero counts. Finish with `listener D T F`, the actual counts of drains,
timeouts and failures. Read those from the host's instrumentation, independently
of the shutdown return value. The [scenario](../spec/vigil/native_listeners.vigil)
checks the recorded results. Its ticks represent observation order only.
Passing these three cases leaves races between concurrent stops untested.

For a working example, see the [C# adapter](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/ListenerOutcomes.cs).
It reads counters while the server runs. The driver waits for one request
report before starting the next, so a counter increase identifies the
outcome. This technique cannot recover ordering with several requests in
flight. To check the integration, make a disposable build that counts one
expired listener twice. The same driver should reject `listener 0 2 0`
even if the server correctly returns `TimedOut` and closes the connection.

### Graceful shutdown adapter

Run the shutdown profile from the repository root or extracted kit. Use a POSIX host with selectable pipes. The runner starts a fresh process per schedule, appending a loopback port and a grace period in milliseconds. Use exactly three connection slots and phase budgets longer than the grace period unless a third argument specifies a request body budget in milliseconds. That argument selects the streaming request handler for the first generation. Keep stdout for LF-terminated control lines and flush each line. Send diagnostics to stderr.

```sh
python conformance/run.py --case shutdown.mixed.expire shutdown -- ./my-lifecycle-adapter
python conformance/check.py --shutdown-adapter conformance/ShutdownAdapter.lean --shutdown-action conformance/ShutdownAction.lean
```

Start with an empty listener. Once the adapter can stop and restart it, exercise a busy listener. The 24 schedules share the same control protocol.

| Cases | State at stop | Expected outcome |
|---|---|---|
| `shutdown.empty.finish` | No connections | Drain immediately and restart. |
| `held`, `stream`, `continue`, `write` | Two clients complete a probe. One stays idle, one starts a partial next head. A third pauses in the named phase. | Close the first two. Let the third finish on release or cancel it on expiry. |
| `read`, `trailers` | Same two waiting clients. The handler consumed a byte and needs the rest of the body or trailer section. | Finish on release, cancel at grace expiry, or fail under an earlier body deadline while the host drains normally. |
| `olderFixed`, `olderTrailers` | Three POST /pull requests. Age the first by half its body budget before the other two enter. | Only the oldest reader hits its body deadline. Finish both younger readers or leave one waiting until grace expires. |
| `shutdown.full.finish` and `shutdown.full.expire` | Three clients each receive the first chunk. | Release all producers together or expire all three under a single deadline. |
| `shutdown.writers.finish` | Three 16 MiB writes are pending. | Read 3, 2, 1 in sequence. Each must complete independently. |
| `shutdown.writers.expire` | Same three pending writes. | Read nothing until all three writes have been interrupted and the host has stopped. |
| `shutdown.mixed.expire` | Same three pending writes. | Read 2 then 3. Both must finish before expiry while 1 stays blocked. Only 1 is interrupted. |

An interrupted write or stream may end with an ordinary close or with a reset. [Our C# and Rattle reset](https://github.com/davidfowl/wirelab/blob/main/spec/TEARDOWN.md#what-if-we-give-up-on-a-reply). A finished one must end with an ordinary close.

#### When a waiting connection hides the active reply

The strict schedule waits for orderly EOF on both waiting connections before releasing the active handler. If that check fails, the [comparison runner](https://github.com/davidfowl/wirelab/tree/main/comparison/kit#why-a-reset-can-hide-a-result) keeps the failure and starts a new process. It sends the same requests and releases the handler or signals `wait` as soon as the host reports `draining` and the observer checks the listener. This second run uses the same grace and body budgets. It cannot change the strict verdict or tell us what the first handler would have done.

The second run records `followUp.peers` for `idle`, `partialHead` and `active`. The first two report EOF, reset, unexpected data, still open or unobserved. They share the original stop observation limit, including its one-second scheduling allowance. Sampling ends before restart. The active check reports `complete`, `interrupted` when the scheduled interruption passed, `failed` with `activeError`, or `unobserved`. A separate `controlError` records a failed host check even if the active exchange completed. A setup failure can prevent all three observations.

For numbered writers, `bodyBytes` and `reader_eof_ms` list the client's observations in connection order (1, 2, 3), even when the clients read in a different order. All times are milliseconds from the observer sending stop. A reader kept blocked until shutdown can report EOF well after the server finished writing or cancelled its write.

If a reader expecting a complete body sees early EOF, the failure includes `writer`, `received_bytes`, `expected_bytes`, `grace_ms`, `draining_ms`, `resume_ms` and `eof_ms`. Compare the time the observer started reading with the grace period before attributing a short response to server cancellation. The observer cannot determine the instant of cancellation from EOF alone.

Implement the following fixture behavior on top of the public server API. Return 200 for each successful response. Use fixed lengths except for the chunked stream.

| Request | Adapter behavior |
|---|---|
| GET /probe | Return `ok` before restart and `new` afterwards. |
| GET /held | Print `entered` from the handler. Wait for release before returning `done`. |
| GET /stream | Write one chunk containing `d`. Wait for release before writing a chunk containing `one` and ending normally. |
| POST /echo | Accept a four-byte upload with Expect. The client waits for 100 Continue before asking the host to stop. Echo the bytes when received. |
| POST /pull | Read exactly `d` and print `reading`. For fixed length read the remaining `one`. For chunked input drain through the end of trailers. Print `complete N` with the actual trailer count or `failed` after confirming a failed operation cannot be retried successfully. Try to return `done` in both cases. |
| GET /write | Write 16 MiB of lowercase `w` while host control remains responsive. Print `writing` when starting the write. Check that the write is still pending at stop and that its final result agrees with the shutdown outcome. |
| GET /write/N | For N equal to 1, 2 or 3, repeat its ASCII digit for 16 MiB. Print `writing` once per write. Report `written N` on success or `interrupted N` on cancellation, as each operation completes. |
| GET /next | Count every invocation, including when writing the response fails. |

1. Print `ready` after binding. When stdin says `stop`, close admission and the listener, initiate draining, then print `draining`. Leave the host control pipe operational.
2. Read `release` or `wait`. Release permits the paused handler or producer to proceed. Wait leaves it paused until the first applicable deadline. The client controls upload and socket progress. Run both variants with a five-second grace for release and one second for expiry.
3. For numbered writes, start with all operations pending. Keep their results separate. Flush each result before reporting stop. Do not serialize independent writes on the same lock. The observer waits for each complete body, EOF and write report before reading from the next socket in the vector's `resume` list. The `wait` command leaves the grace timer running while the client decides which sockets to read. The interrupted IDs may arrive in any order at expiry.
4. After every slot exits, print `stopped Drained 0` or `stopped TimedOut 0`. The number is the actual successor count. On `restart`, rebind in the same process, print `ready` and serve the new probe. The last `stop` needs only the final drained report. Exit successfully.

For `read` and `trailers` the observer requires `complete 0` or `complete 1` respectively before accepting a response. Both failed paths require `failed`, silent EOF and zero successor calls. In `.expire` the peer makes progress halfway through a one-second grace period. In `.deadline` the peer makes progress about 500 ms into a one-second body budget, then asks for stop with five seconds of grace and sends `wait`. The read must still fail at the original body deadline. Only grace expiry should report `TimedOut`. Time the lower bound from sending the prefix or stop, allowing 50 ms early. For the upper bound allow 35% over budget from observing `reading` or sending stop, respectively. These wall-clock tolerances assume a responsive host. If the observer itself wakes after the deadline and finds an exchange already finished, it cannot tell an early host from a punctual one. That run fails with `inconclusive`. Repeat it on a less contended machine.

In `shutdown.read.expire` and `shutdown.trailers.expire`, the observer must finish checking the `failed` line **before 1,350 ms** from sending stop. On a late check, `draining_ms`, `report_wait_start_ms` and `report_checked_ms` give the times since stop when the observer saw `draining`, began waiting for the line and finished checking it. The interval between the last two includes observer scheduling. The host may already have written the line. The cutoff uses unrounded time and comes before the EOF check. The separate `read_ms` on success starts when the observer sees `reading`.

A newly serialized final head signals closure. An already committed head stays unchanged. An expired stream must end without a zero chunk. For the fixed write, the observer keeps the receive window small, waits for the shutdown report before reading on expiry and requires a nonempty proper prefix. A platform that buffers the entire write cannot establish this precondition. The timing checks allow 50 ms for early timer granularity and one second for scheduling after the deadline. These are test tolerances. For expiry, the observer watches all paused non-writing peers together for early completion. It relies on the adapter to witness a pending fixed write because the peer already has readable data.

On Linux, optionally run `python conformance/shutdown.py --sockets -- ./my-lifecycle-adapter`. This samples socket descriptors in the adapter process at readiness, at the pause and after the stopped report. For nonempty runs it requires three additional distinct sockets at the pause and checks that all three disappear before restart. Use a single process without other socket activity. For the numbered writers it also records server send queues in ID order from `/proc/net/tcp` just before stop and after draining starts. Each queue must be nonempty at both samples. The mixed case checks the first queue again after the other two clients finish. These observations do not establish continuous blockage. This diagnostic excludes pollers and other non-socket resources.

#### Can one expired upload cancel its neighbors?

Run one of the four simultaneous-reader schedules against your existing streaming shutdown adapter. It needs three independent readers and one control channel. Flush each event as one complete line.

```sh
python conformance/run.py --case shutdown.olderFixed.expire shutdown -- ./my-lifecycle-adapter
```

All three readers have a 2,400 ms body limit. Reader 1 consumes a byte and the test waits 1,200 ms. Another byte arrives without completing its message. Readers 2 and 3 now consume their first bytes. The host stops admission and starts one 1,800 ms grace period. In `olderFixed` the three bodies are fixed, chunked with trailers, fixed. In `olderTrailers` those roles reverse.

- In `.finish`, reader 2 finishes before the first timeout. Reader 1 fails and closes without a response. Reader 3 then finishes. Expect `stopped Drained 0`.
- In `.expire`, reader 1 fails while the other two are still live. Reader 2 then finishes. Reader 3 makes partial progress and fails at the original grace deadline. Expect `stopped TimedOut 0`.

Each successful exchange needs its own `complete` event, 200 response, `Connection: close` and EOF. Each failure needs `failed` and silent EOF on that socket. Timings in the report are relative to sending stop. Treat an inconclusive timing observation as a failed qualification run. The [Lean rule](../lean/ReaderDeadlines.lean) applies to any number of live readers under its clock assumptions. [TLC](../tla/ReaderDeadlines.tla) checks the three-reader model with discrete time.

#### Can a timeout hide a stalled writer?

A server that waits on client 1 before serving client 2 can still stop on time by cancelling both. [Writers.tla](../tla/Writers.tla) requires that before expiry each reading client have an enabled finish action regardless of other clients. The checker matches the first failed state of the serialized variant to `shutdown.mixed.expire`. Only client 2 has resumed reading. In the loopback test it must receive exactly 16 MiB of ASCII `2` before client 3 resumes. This includes a real scheduling and throughput requirement on the test machine.

[Shutdown.otherRetires](../lean/Shutdown.lean) proves that inserting a different exchange's retirement anywhere in a history cannot change a writer's permission when the clock events stay the same. It assumes the adapter's step laws. Permission alone does not establish that the scheduler runs the writer.

[Shutdown.lean](../lean/Shutdown.lean) takes a model of remaining grace and live exchange IDs. Implement the clock and membership laws for one event in [ShutdownAdapter.lean](ShutdownAdapter.lean). The checker derives the exact surviving set over arbitrary finite histories. Map the stop gate and each retirement to your own code. The proof assumes fresh IDs and a trustworthy elapsed clock. [Shutdown.cfg](../tla/Shutdown.cfg) checks a different abstraction with one active exchange, one idle slot, a queued successor, two ticks and weak fairness for work as a whole. Six controls change admission, output completion, expiry, the deadline, restart or the close field. Removing `NoSuccessor` makes the late dispatch pass. Neither model checks wall-clock scheduling or compiles your server.

#### Does the stop decision implement that rule?

Model your operation in [ShutdownAction.lean](ShutdownAction.lean). For an occupied slot the inputs are whether the exchange is active and whether grace has expired. Map your API to 0 for interrupting reads, 1 for preserving the exchange and 2 for canceling both directions. The [decision proof](../lean/ShutdownDecision.lean) checks every result your relation permits, including whether it rules out the correct result. It then connects preservation to the live set over a finite history. This requires faithful slot ownership and expiry observations.

Try deleting the active case by returning 0 whenever time remains. The proof should fail for `active = true` and `expired = false`. For a contract with implications, try dropping the obligation to preserve that exchange. A correct implementation could still satisfy that weaker contract, but the proof must fail again. The [native Rattle example](https://github.com/davidfowl/wirelab/blob/main/evidence/check-shutdown-action.py) generates the relation from source clauses. Use only trusted Lean files.

### Replay a project in CI

Put the commands you trust in a file named `adapters.json`. This example covers an echo server and a client in the same project. Remove either adapter to start with just one side.

```json
{
  "version": 1,
  "candidates": [
    {
      "name": "my-http11",
      "adapters": [
        {"profiles": ["server", "storage"], "command": ["./my-echo-server"]},
        {"profiles": ["client", "client-api", "duplex", "expect"], "command": ["./my-client", "{port}"]}
      ]
    }
  ]
}
```

```sh
python conformance/test_runner.py
python conformance/suite.py adapters.json --require server --require client > coverage.json
```

Each `--require` applies to **every** candidate. Use `--require-all-for NAME` to require a particular candidate and every profile on it. Removing that candidate or one of its profiles then fails the check even if other candidates pass. The checker validates the whole manifest before starting a process. A candidate can assign each profile to one command. Commands run in the current working directory. Use separate arguments without shell quoting inside the JSON. Ports default to ephemeral. For a fixed port, add a numeric `port` beside `command`. The report includes command arguments, so keep secrets out of them.

The suite prints a summary to stderr. The JSON records the hashes of the manifest, vectors, observers, shutdown helper and suite runner. Each candidate has one row per profile. A failure ends that profile, preserves the failing case and lists unrun cases under `untested`. The next profile can still run. A missing adapter leaves an entire profile untested. Exit 0 means all configured profiles, read modes and handoffs passed. Exit 1 means a test or launch failed. Invalid configuration or a missing required profile returns 2. Save the report alongside your candidate revision and binary hashes. Run [the proof checks](#3-connect-an-implementation-to-a-proof) separately.

A client with a [scripted transport](#control-the-last-read) can also supply `controlledReads` alongside `adapters`. The command must handle both [exact widths](#control-the-last-read) and [terminal events](#distinguish-a-read-error-from-eof). You can start here before wiring up TCP. Save this as `reader.json`.

```json
{
  "version": 1,
  "candidates": [
    {"name": "reader", "adapters": [], "controlledReads": ["./my-client", "--window"]}
  ]
}
```

```sh
python conformance/suite.py reader.json --require-reads-for reader > coverage.json
```

This command requires both read modes for `reader`. Removing the command or renaming the candidate fails validation. A reader with no network adapters has eleven untested profiles. Conversely, `--require-all-for` covers only the eleven network profiles. Combine both flags when both kinds of evidence are required.

Look under `controlledReads` for each mode's result. A failed comparison records the first differing schedule and gives that batch zero credit. The other mode still runs. The totals `passedReadSchedules`, `failedReadModes` and `untestedReadModes` stay separate from network counts. In this kit, each complete client adds 745 width schedules and 1,572 terminal event schedules.

The [project manifest](project.json) is a worked example. Its programs come from the [HTTP/1.1 checkout](https://github.com/davidfowl/wirelab), outside the source kit. With those programs built, run the following from that checkout.

```sh
python conformance/suite.py conformance/project.json --require client \
  --require-all-for ".NET 11" --require-all-for Blood --require-all-for "Native Rattle" \
    --require-pipeline-for ".NET 11" --require-pipeline-for Blood --require-pipeline-for "Native Rattle" \
    --require-pipeline-write-for ".NET 11" --require-pipeline-write-for Blood --require-pipeline-write-for "Native Rattle" \
    --require-switch-failure-for ".NET 11" --require-switch-failure-for Blood --require-switch-failure-for "Native Rattle" \
    --require-pipeline-pressure-for ".NET 11" --require-pipeline-pressure-for Blood --require-pipeline-pressure-for "Native Rattle" \
    --require-pipeline-handoff-for ".NET 11" --require-pipeline-handoff-for Blood --require-pipeline-handoff-for "Native Rattle" \
    --require-request-body-for ".NET 11" --require-request-body-for Blood --require-request-body-for "Native Rattle" \
    --require-source-for ".NET 11" --require-source-for Blood --require-source-for "Native Rattle" \
    --require-download-for ".NET 11" --require-download-for Blood --require-download-for "Native Rattle" \
    --require-reads-for ".NET 11" --require-reads-for Blood --require-reads-for "Native Rattle" \
    --require-handoff-for ".NET 11" --require-handoff-for Blood --require-handoff-for "Native Rattle" \
    --require-forward-for ".NET 11" --require-forward-for Blood --require-forward-for "Native Rattle" \
    --require-tunnel-for ".NET 11" --require-tunnel-for Blood --require-tunnel-for "Native Rattle" \
    --require-close-policy-for ".NET 11" --require-close-policy-for Blood --require-close-policy-for "Native Rattle" \
    --require-server-handoff-for ".NET 11" --require-server-handoff-for Blood --require-server-handoff-for "Native Rattle" > coverage.json
```

The server-only run covers 374 network schedules per public library, plus 48 reader and 3,486 handoff schedules. Separate adapters add pipeline, pipeline write, TCP pressure, pipeline handoff, [switch failures](#fail-a-client-switch), upload, download, request reader, handoff, [close policy](#scope-the-close-exception), [tunnel](#choose-a-connect-destination), [forward proxy](#choose-a-forward-proxy-destination) and deterministic input checks. In the full run, six client EOF vectors alone generate 798 schedules. Compare the obligations as well as the schedule counts. Three separate direct fixtures cover ten client schedules each. Keep those results separate when evaluating library coverage.

### Server adapter

Start listening on `127.0.0.1` at the decimal port appended to your command. The runner reserves an ephemeral port, releases it for startup and makes a readiness connection that closes without a request. It stops the process after the last case. Each schedule gets a new connection. Implement the application behavior in a test handler. The library under test must own HTTP parsing, framing and persistence.

| Method and target | Application behavior |
| --- | --- |
| GET / | Return 200 and the twelve ASCII bytes `Hello World!` |
| HEAD / | Return the metadata of that GET, including its length, without content |
| POST /echo | Return 200 with the decoded bytes and exact length. Add `X-Observed-Note: yes` if a separate X-Note trailer has value `end` |
| Incomplete POST | For this buffered adapter return 400, zero length and close |

The server profile starts with **237 request-line schedules**. Split each of 14 lines at every byte boundary through CRLF. A valid GET must preserve the following HEAD. A rejected line yields one empty 400 with Connection: close, then EOF. Exact single spaces are a strict profile choice under [RFC 9112 §3](https://www.rfc-editor.org/rfc/rfc9112#section-3). [RequestLineSplit.lean](../lean/RequestLineSplit.lean) proves unique decomposition independently of the version policy. For this profile, HTTP/1.2 uses HTTP/1.1 semantics.

```sh
python conformance/run.py --case server.request-line server -- ./my-echo-server
```

The server profile also sends an echo and a successor at every body split. Then it half-closes the input at every incomplete prefix. The client still reads the server's answer. These add **60 schedules**. The exact choice of 400, HEAD length and trailer marker are adapter requirements. RFC 9112 §8 requires treating an incomplete message as incomplete. TCP can combine writes. A separate deterministic segmented reader is needed to force individual read boundaries.

### Storage and reuse

Use the same echo server with a request limit of at least 524,307 bytes. The storage profile sends sizes just below, at and above 8 KiB and 128 KiB, followed by a 524,307-byte body. Each size runs fixed and chunked, once complete and once cut short by a single content byte. That makes **28 schedules**. Successful echoes must preserve a following GET. An incomplete upload must yield 400 and close.

The expected octet at zero-based offset `i` is `(127*i + floor(i/8192)) mod 256`. A repeating 256-byte pattern alone can hide a duplicated block. Here adjacent 8 KiB blocks differ. The first chunk has `floor(size/3) + 1` bytes. Adjust the `sizes` in [cases.json](cases.json) to include your allocation boundaries.

For your implementation, record which blocks are full, the number of valid bytes in the final block and when ownership passes to the application. A wire test cannot tell whether a later request overwrote memory retained by a handler. Keep the first body across a second request and check it after the connection closes. Count outstanding rentals before and after cancellation. See the [C# tests](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/BodyLifetime.cs) for the lifetime check.

### Streaming server adapter

Use the same process convention and implement these test routes. Run **eleven schedules**. For each successful multi-write body, include an empty write between segments. The stream profile checks exact chunk boundaries as a local policy so coalescing a pair of writes into one legal HTTP chunk would fail this particular profile.

| Target | Producer behavior |
| --- | --- |
| /stream/fixed | Declare length 3. Write `a`, await completion, then write CR LF |
| /stream | Same writes without a known length. Emit a chunk per write |
| /stream/fail | Fail after committing the first chunk. Close without the zero chunk or a second status |
| /stream/empty | Unknown size. Perform one empty write and return successfully. Only the terminal chunk goes out. |
| /stream/short | Declare three bytes, write one and return. Close after that byte. |
| /stream/over | Declare two bytes. Write `a`, then try `bc`, then `b`. Ignore both failures. Close after `a`. |
| /stream/tail | Same as /stream/fixed with optional X-End trailer set to yes. With TE nominated and trailers offered, announce it and use chunked framing. Without an offer, omit the announcement and trailer and send a fixed response. |
| /stream/tail-short | Same offer and declaration. Return success after one byte. Close before the zero chunk and trailer. |
| HEAD /stream and /stream/fixed | Skip production in both. The first omits framing fields. The second sends Content-Length 3. |
| /ok | Return 200 and zero length |

The runner queues /ok behind each first request. Success must preserve that request. Failure must prevent a response to it. A correct byte sequence cannot establish that the producer really suspended. In your own transport tests, stall a write, force cancellation, and check that memory stays valid and the next request cannot run until the lease ends.

### Buffered admission adapter

Use the same port convention. Give the listener at least three available connections, a **three-byte** decoded request limit and a **four-byte** shared budget. GET and POST to `/ok` return 200, exact Content-Length and a copy of the decoded body. Configure the library to make the admission decision. A handler that makes it after reading the body is too late.

For this optional policy, reserve the declared length for fixed uploads and three bytes for chunked uploads. Refuse individual oversize declarations with 413. If the charge would exceed the shared budget, send 503 immediately, even without Expect. Both refusals require zero length and connection close. A grant with Expect sends 100 before reading the body. Keep the reservation through response completion or abort. Return 400 and close on incomplete input or decoding failure.

The [cases](cases.json) name each connection. The first occurrence opens a socket. `endInput` half-closes its sending side. A 100 keeps it live. A complete final response must be followed by EOF. The overlap and input-failure schedules use only `/ok`. Run just one with `--case admission.overlap` or `--case admission.release`.

The two producer schedules add an application gate. Implement these three paths in the adapter. Use the public response API and keep the gate outside any lock needed by the other handlers.

| Request | Handler behavior |
| --- | --- |
| POST /hold with `abc` | Start 200 with Content-Length 3 and Connection close. Write and flush the first byte `a`. Wait for one release, then write `bc` and finish. |
| POST /hold-fail with `abc` | Start and wait identically. After release, fail the producer. The connection must end immediately after `a`. |
| GET /release | Signal exactly one waiting producer. Return 200 with zero length and close. Reset the gate between waits. |

The observer reads the head and `prefix`. It then asks for two bytes of capacity and expects refusal. A one-byte request must still receive 100. Keep it outstanding. Check silence on the writer for `quietMs`, then send the bodyless release even though free capacity is zero. The observer requires `finish` to supply exactly the missing bytes, or `abort` to leave the response incomplete. A three-byte charge must now fit and an extra byte must fail. Finally finish both outstanding uploads.

If your application can suspend, use an asynchronous wait. A synchronous wait on a shared socket thread can strand the very request that must release it. This profile exercises a local policy. The quiet window samples the wait. It cannot tell whether the entire response had been buffered privately or prove the duration of a real scheduler delay.

### Pause a streaming response while another connection runs

Run `python conformance/writer_pressure.py -- ./my-server` on Linux.
The observer appends three arguments, a loopback port, a worker count
of two and a request body budget in bytes. Serve IPv4 on 127.0.0.1.
Use a two-second response write budget. On stdin EOF, stop accepting,
drain and print only `stopped` with a newline on success.

| GET | Required response |
| --- | --- |
| `/bytes/16777216` | 200 with Content-Length 16777216. Generate 16 KiB pieces, byte i equal to i modulo 251, starting at zero. |
| `/mark?name` | 200 with Content-Length and the literal query including the question mark. Honor Connection close. |

The [observer](writer_pressure.py) pipelines a marker behind a slow
download. It checks the server side of the connection in `/proc/net/tcp`
on both sides of a separate GET. The GET must finish within one second
while both samples show queued output. When reads resume the observer
requires the entire body, the marker and EOF in that order. On a second
connection it holds reads through expiry. Only a nonempty proper prefix
may arrive, and then EOF or a reset. Both cases require another GET within one second
on a fresh socket, on the same listener.

The expiration check requires a queued ESTABLISHED sample starting at
least 1.95 s after sending the request. Within 2.70 s of reading the head
a sample must show a queued FIN_WAIT1, or no connection after a reset.
The client must then see the same ending. These are two observer
clocks around the same write budget. Missing either sample fails the
check, including when the observer itself runs late. Time tolerances
are local policy. RFC 9112 §§6.3, 8 and 9.3 define the length boundary,
incomplete message handling and conditions for reuse.

### Output pressure adapter

Run a fresh, shared, in-memory store on the supplied port. A PUT creates a new key with status 201 and an empty response with zero Content-Length or a single terminal chunk. A GET returns 200 with the exact stored bytes and Content-Length. Use fixed lengths on both GET paths. Honor connection close and support 32 pipelined requests on a single connection. The runner creates `/large` (512 KiB with period 251) and `/small` (three bytes including NUL and FF).

1. Client A pipelines 16 alternating pairs of large and small GETs. It reads the first response head and one content byte, then stops reading.
2. Client B connects and must receive a complete small response before A resumes. B stays connected.
3. In the first schedule, drain A and verify every remaining byte, each response boundary and EOF. In the second schedule, close A with unread output.
4. Client C must get a complete reply. B must still be reusable.

**If you have a fixed connection limit**, run `python conformance/run.py --slots 8 pressure -- ./my-store` with your actual limit of open connections in place of 8. If your server serves fewer requests at a time than it holds connections, set both to the same number for this profile. Or add `"slots": 8` to a manifest adapter that runs only `pressure`. The range is 2 through 256. The runner first fills all but two slots with live connections. It queues C while A and B still occupy those two slots and checks for 100 ms of silence. After A resumes or disconnects, C must finish while B and all the other original connections are still open. The runner then reuses each one. B and the others keep their slots by sending the first four bytes of their next request. A server may [close an idle connection](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) to make room for C, but not one that has started a request. A TCP handshake alone never counts as a reply.

With three or more slots the runner also queues two requests on separate connections behind two paused writers and keeps every other slot live. It releases the writers in both orders, independently resuming or disconnecting each one. Only one queued peer may reply after the first release. Either peer can win. That peer must serve another request and stay open while the second waits. The runner checks the remaining peer for another 100 ms of silence before releasing the other writer. It then uses every live connection again and checks the closing responses and EOF. While requests are queued, a server may [end a connection with a reply that says `Connection: close`](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). The runner then requires EOF, requires one queued peer to get that slot, and queues the closed client again. A close without the warning fails, and so does one with nobody waiting. These eight additional schedules exercise partial recovery without imposing FIFO admission. Silence cannot reveal when a worker acquired a slot.

Without a slot count, the runner connects C after A exits. That checks continued service but leaves recovery of a particular slot untested. The [project manifest](project.json) uses the bounded version. As a negative control, try seven slots against an eight-slot server. An early reply from C should fail the quiet check.

Both modes request a 16 KiB socket receive buffer before connecting A. Socket buffering can hide stalled writes. The test checks observed progress and ordering, not a specific syscall or scheduling mechanism. The silence window is a sample. A platform that buffers the entire pipeline may legitimately serve C early. Confirm the sender queue and size the workload for that platform before interpreting the result. The eight-second socket timeout is a test safeguard, not an HTTP deadline.

### Client adapter

The runner starts a local origin on port 18093 by default. Use `--port 0` before the profile to allocate a free port. The runner replaces a standalone `{port}` argument with its number. A new adapter process gets `HTTP11_PORT` and arguments such as `exchange HEAD GET GET`. Send requests sequentially on one connection to /1, /2, /3 with Host equal to `127.0.0.1:PORT`. Publish each complete final response to stdout as ASCII `STATUS SPACE BYTE_COUNT LF` immediately followed by exactly that many raw content bytes. Skip interim responses. Do not add a newline after the body.

Exit 0 on success. For either incomplete case exit 1, publish nothing, and do not issue another request. This is the buffered completion contract. A streaming consumer may already have observed a prefix and must report failure separately. The runner sends each reply whole and bytewise for **ten schedules**. This includes a binary reply terminated by EOF and an empty chunked 205 followed by a 204. Read the entire zero chunk and trailer terminator before sending the next request.

### Client library adapter

Run `client-api` against the same executable for **six additional schedules**. Drive one public connection object. Let the library serialize, parse and decide whether another send is allowed. The adapter must attempt every method listed until a send fails. Do not reconnect or implement a second HTTP parser in the adapter. See the [three adapter implementations](https://github.com/davidfowl/wirelab/tree/main/examples/client).

| Arguments | Observation |
| --- | --- |
| `sections POST` | Send the five octets `61 00 ff 0d 0a` and two X-Test fields in order, one then two. The runner checks the method, target, Host, Content-Length, absence of Transfer-Encoding and the exact bytes against `request`. |
| `exchange GET GET` with a closing 200 | Publish the first result, refuse the second send and exit 1. The origin holds its side open (`holdOpen`) until the client closes. Waiting for EOF cannot pass. |
| `exchange GET GET` with content on 205 | Exit 1 with empty stdout and no successor. This profile rejects content instead of exposing it to the application. |

In `sections` mode, precede the normal stdout record with the final header section, then the trailer section. For each, write every field in order as lowercase name, colon, value stripped of leading and trailing SP and HTAB, then CR LF. Finish **each** section with an empty CR LF line. Keep repeated names separate. The 103 field must disappear, both final X-Note fields must survive and the trailing X-Note must stay in the second section. [cases.json](cases.json) gives the complete octet strings.

### EOF and a second send

Use this profile with a buffered HTTP/1.1 connection. It tests the distinction between a complete result, permission to reuse the connection, and bytes actually sent on a second call.

```sh
python conformance/run.py --port 0 eof -- ./my-eof-adapter '{port}'
python conformance/run.py --port 0 --case eof.fixed --cut 41 eof -- ./my-eof-adapter '{port}'
```

The second command cuts a four-byte body after three bytes. Change 41 to 42 for the complete body and a real successor. The runner appends `METHOD COUNT` to the command. It starts one process per vector. Repeat these steps COUNT times, then exit 0 even when an individual HTTP operation failed as expected.

1. Connect a fresh public client to `127.0.0.1:PORT`. Send the supplied method to `/1` with that authority and no request body.
2. Report the result and the public connection's current ability to send. On success write ASCII `STATUS LENGTH STATE` followed by LF and exactly LENGTH raw decoded bytes, without a trailing newline. STATE is `ready` or `closed`. For an incomplete response write `failed STATE` followed by LF.
3. **Always try GET /2 on the same object**, including after failure. Report success in the same format or write `refused STATE` followed by LF for a local refusal. An attempted transport exchange that fails must report `failed STATE`. Do not reconnect, retry or infer readiness from status. Close the object before the next trial.

For each vector the origin sends every prefix, including zero bytes and the entire response, first in one write and again in one-byte writes. TCP can coalesce those writes. The 399 offsets produce 798 independent connections. The runner checks the first request, response records, absence or presence of the successor, and the final transport close. It withholds FIN for a complete self-delimited response, including one advertising close. A legal second GET receives a closing 204.

| Case | What the client must observe |
|---|---|
| `eof.fixed` | Only the entire body allows publication and another send. |
| `eof.fixed-close` | The complete body is deliverable. The next call must fail locally. |
| `eof.hints-trailer` | Keep the request outstanding through 103, the last payload byte, zero chunk and all trailers. Only the final LF finishes it. |
| `eof.head` | The final empty line completes HEAD even with a nonzero Content-Length. |
| `eof.reset` | A 205 with chunked framing still needs a complete terminator. |
| `eof.until-close` | Every orderly FIN after a complete head supplies a valid body boundary, even for the empty body. No reuse. |

The [Lean model](../lean/ClientBoundary.lean) assumes a valid prefix, an accurate head boundary and encoded length, and an orderly end of input where required. `python conformance/check.py --lean` compares the modeled length and reuse decision to the observer for every offset. This leaves validation of those supplied boundaries and decoding to the implementation. The [worked implementation and mutation](https://github.com/davidfowl/wirelab/blob/main/spec/CLIENT-EOF.md) show what escapes if the adapter stops after the first error.

### Pipeline requests on one connection

Declare `"pipeline": ["./my-client", "--pipeline"]` beside `adapters` and require it with `--require-pipeline-for my-client`. To run the observer alone use `python conformance/pipeline.py -- ./my-client --pipeline`. The [observer](pipeline.py) appends `PORT MODE`. Use IPv4 loopback and Host `127.0.0.1:PORT`. Set the interim limit to one per request.

1. Submit `HEAD /1`, `GET /2` and `OPTIONS *` together. Send only the Host field. The observer waits for the exact three requests before replying. This exposes a serial sender.
2. For every complete final, print `STATUS DECODED_BYTES BYTE_SUM TRAILER_COUNT` in decimal. BYTE_SUM adds the unsigned decoded octets. Mode `stop` aborts the callback after the first final. Mode `read` accepts every complete final.
3. Print `end SUCCESS READY` using 1 or 0 for each flag. Success requires all three finals and successful delivery. Ready means another request is permitted. When ready, send `GET /next`, check for a closing 204 and close. Exit zero even for an expected HTTP error.

The 160 schedules include 142 premature EOF positions and nine exchanges under two write patterns. TCP can combine writes. For a 101 the bytewise pattern sends the status line’s final LF together with the blank line, since a client can reject at the status line. [Lean](../lean/ClientPipeline.lean) proves that a closing final discharges exactly its own request. The [model](../tla/ClientPipeline.tla) varies the order in which an intermediary relays messages, preserving FIFO within each direction.

### Stop a pipeline write

Declare `"pipelineWrite": ["./my-client", "--pipeline-write"]` alongside `adapters`. Require it with `--require-pipeline-write-for my-client`. To run the [observer](pipeline_write.py) independently use `python conformance/pipeline_write.py -- ./my-client --pipeline-write`.

For each input line `WIDTH CUT REPLIES_HEX` create a fresh duplex test transport. Submit `HEAD /1` and `GET /2` together as HTTP/1.1 requests with only `Host: test`. The batch is 63 bytes. Make the two 204 responses available from the start so an unintended read is visible.

1. Accept at most WIDTH bytes per transport step. If CUT is a number, accept exactly that many bytes in total, then fail the write. CUT zero fails on the first attempt. A dash means no failure. On an all-or-error stream, simulate the short steps inside the stream operation.
2. Record success, permission for another request and the count of delivered finals. If retired, attempt `GET /next` on the same client. Require local rejection. Include any extra outbound bytes in the log.
3. Print `SUCCESS READY COUNT FETCHED WRITES_HEX` with flags 0 or 1, decimal counts and a dash for an empty write log. FETCHED is the number of response bytes read from the transport.

We run 63 successful widths and 63 failure positions at each of two widths. For CUT 32 the peer received exactly HEAD. The expected output begins `0 0 0 0`. This local policy ends the batch immediately on failure. The sending application cannot infer whether the peer acted on the complete request. [Lean](../lean/PipelineWrite.lean) covers prefix arithmetic under honest write counts. [TLC](../tla/PipelineWrite.tla) checks a bounded race with late completion. The portable schedules do not measure kernel stalls or cancel blocking system calls.

### Exercise a blocked TCP write

This optional Linux profile uses loopback and a connected TCP socket inherited as file descriptor 0. Declare `"pipelinePressure": ["./my-client", "--pipeline-pressure"]` and require it with `--require-pipeline-pressure-for my-client`. Run the [observer](pipeline_pressure.py) alone with `python conformance/pipeline_pressure.py -- ./my-client --pipeline-pressure`.

The observer appends PORT and TIMEOUT_MS. Use the supplied socket and authority `127.0.0.1:PORT`. Apply the timeout to the batch write or the entire exchange. Time the public pipeline call with a monotonic clock.

1. Submit one batch containing HEAD /first and eight GET requests, /0 through /7. Each request has Host first. Each GET also has X-Pad with exactly 7,500 lowercase x characters. Use a single space after each colon. Count the 204 responses delivered to the application.
2. Record the batch outcome and reuse permission. On success, send GET /next on the original connection. After failure, verify local refusal of GET /forbidden, then open a fresh loopback connection to PORT and send only GET /fresh. Each successor has just Host. Expect a closing 204.
3. Print `OUTCOME COUNT READY ELAPSED_US` on stdout. READY is 0 or 1. Report `complete` or `timeout`. The optional `--cancel` argument before the command separator adds a fourth run with `cancel` appended to the adapter command. Cancel from the caller at the same interval and report `cancelled`.

| Schedule | What the peer does | What must happen |
|---|---|---|
| stopped | Withhold all reads until the new GET arrives. | Timeout, zero deliveries, no reuse, a proper prefix containing HEAD |
| slow | Read up to 2 KiB every 100 ms until recovery. | Same result despite partial progress |
| resume | Drain the batch after observing backpressure. | Nine deliveries and a successor on the same socket |

The runner samples SIOCOUTQNSD twice, 25 ms apart. Failure to observe queued bytes fails the check. A fully written batch followed by a response timeout also fails. The two 600 ms timeout scenarios allow 540–1,200 ms of measured time to accommodate scheduling noise. The resume case allows 4 seconds. These are experiment settings. The standalone JSON includes the number of complete heads visible at recovery and after draining. Exact counts depend on kernel buffering. [Lean](../lean/DelayedDelivery.lean) and [TLA+](../tla/DelayedDelivery.tla) explain how the old stream can still deliver a request after a new one starts.

### Switch after a pipeline

Declare `"pipelineHandoff": ["./my-client", "--handoff"]` and require it with `--require-pipeline-handoff-for my-client`. Run the [observer](pipeline_handoff.py) separately with `python conformance/pipeline_handoff.py -- ./my-client --handoff`. This capability is independent of the pipeline and single-switch adapters.

Use a fresh scripted transport per row. Read `OP WIDTH INPUT_HEX`. Each read returns the smaller of WIDTH and the remaining bytes, followed by EOF. A dash means empty input. Allow one interim per request. Use exactly `Host: origin.test:443` as the only field on each ordinary request.

1. Send `HEAD /1` and `GET /2` as one HTTP/1.1 pipeline. Count delivered finals. Record batch success and permission for another request separately.
2. Attempt the indicated switch on the same connection even after batch failure. Use `batch-connect` for CONNECT and `batch-upgrade` for the single chat/Ab offer described in the [handoff observer](handoff.py). A retired connection must refuse locally without writing a byte.
3. Print `COUNT SUCCESS READY STATUS FETCHED PAYLOAD_HEX WRITES_HEX`. Use 0 or 1 for each flag, `blocked` for local refusal and `failed` for an incomplete switch response. FETCHED counts bytes read since the start through the switch decision. Include both requests and any subsequent bytes in WRITES_HEX. Only a successful switch writes `00 ff` and reads the opaque stream to EOF. Use a dash for empty payload.

Each client runs 1,094 schedules. For 250 aligned reads the next response starts in a fresh read. For 250 surplus reads at least one byte beyond the second final is already buffered. Both cases deliver two finals. Only the aligned case permits the switch. The other schedules cut the batch or switching head short, close explicitly or finish the body by EOF. Scripted input controls what the reader has fetched. It cannot establish when bytes reached a socket. The [bounded model](../tla/PipelineSwitch.tla) relates three incorrect ownership decisions to these schedules.

### Stream a request into a handler

A handler can finish before the request does. [request_body.py](request_body.py) observes application events between writes on TCP. The peer withholds the body until dispatch and withholds the remaining content until the first byte reaches the handler. A buffered server cannot pass by returning the same final response.

Set `"requestBody": ["./my-server", "--request-body"]` alongside `adapters`. Require it with `--require-request-body-for my-server`. Run it separately on a POSIX host with `python conformance/request_body.py -- ./my-server --request-body`. The runner appends one action argument. Listen on IPv4 loopback, print the assigned port, accept one connection and exit after closing it. Flush each event on its own stdout line.

1. On POST /, print `head`. Respect Expect. Read one decoded byte, verify it equals 97 and print `first`.
2. For `stop`, print `partial` and return a bodyless 200 with Connection close immediately. The peer waits without sending EOF.
3. For `read`, read and verify the remaining bytes `bc`. For `drain`, discard the remaining content while validating the framing. After success print `complete N` where N is the number of trailers. Return a 200 with Content-Length 0. Honor Connection close. An incomplete body instead requires a 400 with Content-Length 0 and closure, without a completion event.
4. On GET /next, print `next` and return 204 with Connection close. Never dispatch this request before the entire preceding message has been consumed.

The 48 schedules include both framing choices, Continue, explicit close, early return and every premature EOF after the initial byte while draining. These status codes and drain choices are this profile's policy. The [Lean contract](../lean/RequestEnd.lean) specifies when the next byte is available. The [TLA+ model](../tla/RequestEnd.tla) separates handler return from message completion. All three public libraries declare this adapter. The direct fixtures have no handler interface.

### How far can a client read from an upload?

[SourceRead.lean](../lean/SourceRead.lean) supplies a read-window contract and a counterexample for clients borrowing a stream. For a known length, stop at the end of the prefix. For an unknown length with a decoded size limit, request at most one byte at the limit to distinguish EOF from overflow. Reject any overflow without writing the extra byte or a zero chunk. These source ownership rules are library policy.

Try a stream containing `abcd` with a two-byte limit. A fixed upload of length two consumes `ab` and leaves `cd`. An unknown length upload consumes `abc` and fails, leaving `d`. Record the source cursor in addition to the outgoing bytes. A client that also reads `d` can send the same bytes and report the same error. The proof assumes a conforming source, successful frame writes and a stop at the first excess read. It excludes pending operations and failed writes. The network profiles do not observe the source cursor.

[source.py](source.py) checks 67 loopback exchanges. Set `"source": ["./my-client", "--source"]` beside `adapters` and require it with `--require-source-for my-client`. To run this observer alone, use `python conformance/source.py -- ./my-client --source`.

The observer appends six arguments, `PORT LENGTH LIMIT SIZE WIDTH EXPECT`. Use a fresh connection to IPv4 loopback and a POST to `/echo`. A dash in LENGTH selects chunked output. The source has SIZE bytes starting at 97 and increasing by one modulo 256. Return up to WIDTH bytes per read. LIMIT caps the decoded request. EXPECT is 1 for a 100-continue request. After completion or failure, report `STATUS CONSUMED READY RECEIVED` and close. Use status zero for failure. READY is 1 if a second send is permitted. RECEIVED counts downloaded bytes.

The observer expects this project's exact field order, lowercase hex and one chunk per positive read. These are test fixture choices. An implementation with different legal chunk boundaries needs a separate serialization profile. Cases include short and long sources, fragmented binary data, zero budgets, early refusals and a 103 followed by a grant. The three direct fixtures have no source adapter.

### Stream a reply

A download can fail after every decoded byte has arrived. The last chunk, trailers or a destination operation can still be incomplete. [download.py](download.py) tests which **prefix** reached the application, when the first write occurred, whether the operation succeeded and whether the connection accepted another request.

Add `"download": ["./my-client", "--download"]` alongside `adapters` in your manifest. Run `python conformance/suite.py manifest.json --require-download-for my-client` using the candidate name from that file. To run only this adapter, use `python conformance/download.py -- ./my-client --download`.

Each input line is `METHOD WIDTH HEX END`. Use a fresh public client and one request per row. Supply at most WIDTH bytes per read from HEX. A dash means no bytes. After the last byte, return EOF for `fin` or raise a read error for `error`. For `sink`, fail the first nonempty destination write without accepting any bytes. Never pass expected lengths to the client.

Print seven space-separated fields per line.

| Field | Observation |
|---|---|
| Status | Final status on completion, otherwise `failed`. |
| Decoded prefix | Lowercase hex for the bytes the destination accepted, including on failure. Print `-` when empty. |
| Trailer count | Count in the completed result. Use zero on failure. |
| First write | Total transport bytes fetched at the first attempted write. Zero for no write. |
| Fetched | Total transport bytes fetched when the operation ends. |
| Reuse | `ready` or `refused`. After refusal check that a second request sends nothing. |
| End | `fin`, `error` or `unread`. A self-delimited message can finish before the next read. |

The 2,447 schedules require prompt delivery of the first available body slice. This is an application policy. [RFC 9112 §§6.3 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) govern framing and incomplete messages. The observer derives payload offsets from annotated fragments, then varies transport cuts without asking the reader to parse its own expected answer. [Download.lean](../lean/Download.lean) assumes correct identification of those fragments. It relates accepted writes, content permission and the wire boundary to completion and reuse. To expose a weak test, defer the first write until completion, or reject a nonempty 205 only after forwarding it.

### Control the last read

A TCP sender cannot force a client to receive exactly 43 bytes in one read. If your client accepts a scripted transport or an incremental byte feed, use [window.py](window.py) alongside the loopback profiles. This separate check requires control over the exact input width. It is outside the eleven-profile score.

```sh
python conformance/window.py -- ./my-client --window
python conformance/check.py --reuse-adapter conformance/ReuseAdapter.lean
```

The runner starts one process and sends ASCII lines on stdin. Read until EOF and process each line on a fresh client. Keep stdout for one answer per line in the same order.

1. Parse `METHOD WIDTH INPUT_HEX`. Send METHOD to `/1`. Deliver WIDTH bytes per transport read, shortening the last block only at the end of the supplied input. Count the bytes actually handed to the client. Never split at a guessed HTTP boundary. If your API always requests fewer bytes, use a feed interface or report this check as unsupported.
2. Record the first published status and body. For a client reporting itself closed, attempt GET /2 on the same instance. Require local refusal without any additional writes. Exit nonzero on any error or unexpected send.
3. Write `STATUS BODY_HEX FETCHED STATE` followed by LF. Use lowercase hex or `-` for an empty body, decimal counts and `ready` or `refused`. The [C# adapter](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/WindowProbe.cs) uses only the public API and a test stream.

The runner uses the five self-delimited EOF vectors, with and without one extra octet, at every width from 1 through the supplied length. Close-delimited content has no unowned suffix before FIN. For the 42-byte fixed reply followed by one byte, width 2 gives `200 6100ff62 42 ready`. Width 4 gives `200 6100ff62 43 refused`. Both results preserve the body. Readiness concerns only bytes already fetched. It says nothing about bytes waiting in the kernel or a future read.

Replace [ReuseCandidate.gate](ReuseAdapter.lean) with your decision after successful framing. Prove both directions of [Refines](../lean/ClientWindow.lean), including the positive obligation to allow a clean persistent connection. This is a single-outstanding-request policy. A pipelined client must first establish who owns the next bytes. The checker connects the decision to [ClientAdapter](ClientAdapter.lean) across arbitrary read sizes and any number of accepted informational responses. `--lean` also simulates every read width and checks the observer against your gate. For a reader that replaces an exhausted buffer on refill, map each advance and refill to [Cursor](../lean/ClientWindow.lean). The derived `clientCursor` theorem uses the unread count in the current buffer to account for every byte across all preceding reads. It assumes that advances fit and the parser consumed exactly the framed reply. Try passing zero from the caller on every response. The helper proof can still succeed. The first extra byte must break the transport test.

### Distinguish a read error from EOF

```sh
python conformance/window.py --endings -- ./my-client --window
```

Extend the controlled transport with one optional input field. The new lines are `METHOD WIDTH INPUT_HEX END`, where `-` represents an empty input. Keep returning the supplied data as before. Only when the client requests more bytes should the transport return an orderly EOF for `fin` or a permanent I/O failure for `error`. Keep this signal separate from the bytes. Returning an empty buffer for both outcomes defeats the test.

Write `STATUS BODY_HEX FETCHED STATE OBSERVED`. Use `failed -` in the first two fields when the API reports failure without publishing a reply. Record `fin` or `error` only if a read actually encountered that signal. Otherwise report `unread`. On a retired connection always check the second call for a local refusal and no further writes.

The 19 bytes `HTTP/1.1 200 OK\r\n\r\n` contain a complete head with no explicit body length. The two rows differ only in the result of the next read.

| Input | Output |
|---|---|
| `GET 1 485454502f312e3120323030204f4b0d0a0d0a fin` | `200 - 19 refused fin` |
| `GET 1 485454502f312e3120323030204f4b0d0a0d0a error` | `failed - 19 refused error` |

Test every prefix from the six EOF vectors with both endings. Deliver the prefix whole and one byte at a time, counting widths only once for cuts zero and one. That gives 1,572 schedules. A complete self-delimited response must finish before consuming either signal. A pending error at the transport can still affect a future operation. This sequential API reports eligibility to send, with no promise that the peer is still reachable.

[ReadEnd](../lean/ReadEnd.lean) proves the publication rule for arbitrary segment sizes given valid prefixes and truthful boundaries. With `--lean`, the checker also compares the observer against the model on all 1,572 schedules. This models a reported read error. It cannot establish when a particular OS or TLS library will deliver an error.

The project adapters implement the same input protocol with a [Blood network effect](https://github.com/davidfowl/wirelab/blob/main/tests/library/blood/window.blood), a [native Rattle transport](https://github.com/davidfowl/wirelab/blob/main/src/rattle/checks/window.rs) and a [.NET stream](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/WindowProbe.cs). Keep the expected answers out of these adapters.

### Fail a client switch

Declare `"switchFailure": ["./my-client", "--switch-failure"]` and use `--require-switch-failure-for my-client`. Run [the observer](switch_failure.py) alone with `python conformance/switch_failure.py -- ./my-client --switch-failure`. This optional profile tests the public client with a controlled transport. It requires a fixed serialization for byte comparison.

Read one line per exchange, `OP WIDTH CUT REPLY_HEX`. Start a fresh HTTP connection to `origin.test:443`. Use CONNECT to that authority for `connect` or GET /chat offering `chat/Ab` for `upgrade`. The request fields and their order are in [REQUESTS](switch_failure.py). The transport caps each step at WIDTH bytes. A write-all API can perform the steps inside a single call.

* CUT is the number of request bytes to accept before failing a write, or `-` for no write failure. Preload the reply even on a failed write.
* REPLY_HEX gives all available input, with `-` for empty. A further read raises a connection reset. Never synthesize EOF.
* Count releases of the underlying transport. Where close can report failure, inject a second, distinct error during disposal. Keep the primary outcome observable.

Print `OUTCOME FETCHED BEFORE AFTER SENT_HEX`. Use `write` or `read` for the corresponding transport error, `refused` for the complete 403, and `switched` for a successful grant. FETCHED counts bytes read. BEFORE counts releases at operation completion. Dispose any returned protocol owner, then report the final count AFTER. SENT_HEX records every accepted request byte or `-`. No operation leaves HTTP reusable.

| Schedules per library | Required observation |
|---|---|
| 286 interrupted writes | Exact proper prefix, zero reply bytes fetched, one release |
| 572 resets while reading | Read failure even after an interim response, one release |
| 8 complete refusals | Refusal survives disposal, one release |
| 8 grants | Zero releases before transfer, one after protocol disposal |

The widths are 1 and 8,192. Response prefixes shared by different finals are tested once per operation and width. [SwitchDeadline](../lean/SwitchDeadline.lean) adds time to the ownership rule. Local clock tests are counted separately.

### Check a counted echo

Run `python conformance/echo_relay.py -- ./client --handoff`. The [standalone observer](echo_relay.py) appends `batch-upgrade PORT 2`. Use `--infer-count` before the separator if the adapter reads the size from stdin itself. The observer supplies two bytes, `00 ff`, then closes stdin.

1. Connect to 127.0.0.1 on PORT. Send HEAD /1 and GET /2 in one pipeline, with just Host set to `localhost:PORT` on each request. Read both 204 replies.
2. Send GET /handoff with the same Host, Connection set to Upgrade and Upgrade set to `fixture/1` in that order. After the 101, send the two input bytes. Copy the echo to stdout. Wait for both bytes before shutting down the write side. Require EOF next.
3. On a short echo exit with code 1 and write `UnexpectedEof` on stderr. Stdout may contain the received prefix. On a complete echo exit with code 0. The observer compares the contents independently.

The first exchange holds the final echo byte for 200 ms and checks that the socket stays open during that sample. The next three replay [EchoRelay](../tla/EchoRelay.tla) terminal outputs. Empty and one-byte echoes must fail. The same-length substitution `00 00` must reach stdout so the observer can reject it. These four checks exercise a specific post-Upgrade protocol and sit outside the suite totals. Waiting for a known length is only appropriate if the peer can reply without first observing EOF.

### Check retirement and cancellation

[Retirement.lean](../lean/Retirement.lean) models a busy connection that can be released or transferred. Supply the constants from your close and claim decisions, prove `Valid` and apply `firstOwner`. Implementations using different state representations can target `winners` directly. [Retirement.tla](../tla/Retirement.tla) separates the cancellation sample from the ownership change. Run both with the proof commands below.

For a local adapter, let write, flush and read each report success after cancellation. Count the next operation, including calls that would immediately fail. Try a partial response head and a complete switching response with an opaque suffix. A cancellation observed at the handoff checkpoint must prevent publication. Also exercise a close that throws immediately and one that fails after suspension. Check the original result, the separate cleanup error, the delivered response count and refusal of another request. Explicit disposal belongs to its caller. Language-specific lifetime tests are separate from the wire schedule totals.

### Choose a forward proxy destination

Run `python conformance/forward.py -- ./client`. Add `"forward": ["./client"]` to the candidate and require `--require-forward-for NAME`. The [observer](forward.py) appends `--forward PORT METHOD AUTHORITY TARGET MODE`. Preserve empty arguments. Treat the loopback connection as a proxy with default authority `proxy.test:8080`. Do not resolve any name.

1. Preflight a pipeline of `HEAD /first` via `first.test`, the supplied method and target via the supplied authority, and direct `OPTIONS *`. In `header` mode also try to set `hOsT: other.test` on the second request. Otherwise the mode is `normal`.
2. Write the entire accepted batch before reading the three 204 responses. On local rejection write nothing. Count only final responses to the batch.
3. In either case send `POST /last` via `last.test` with the two bytes `ok` and Content-Length. Await 204. Send direct `GET /next`, await the closing 204 and check retirement. Print the batch count and LF.

Expect 33 schedules per participating client, reported under `forwards`. The observer checks every byte, including field order and the absence of extra headers. Those are adapter choices. The [Lean proof](../lean/Forward.lean) assumes validated inputs. [TLC](../tla/Forward.tla) interleaves two messages across three actors and replays three changed request prefixes against the observer. A proxy can repair Host before the origin sees it.

### Choose a CONNECT destination

Run `python conformance/tunnel.py -- ./client`. The [observer](tunnel.py) appends `--tunnel PORT DESTINATION` or `--tunnel-compat PORT DESTINATION`. For these 50 socket cases add `"tunnel": ["./client"]` to the manifest and require `--require-tunnel-for NAME`. The observer supplies the mode flag. A client with only a strict mode can reuse the strict cases through `tunnel.observe` and report the compatibility cases as unsupported.

1. Connect to loopback with default authority `localhost:PORT`. Pipeline HEAD /1 and GET /2. Read both 204 replies.
2. Use the public CONNECT API with the explicit destination. If local validation fails, send the original batch again, read the two replies and print `invalid` followed by LF. After a refusal, verify the connection is retired and print `refused` followed by LF.
3. On success, verify the HTTP handle has retired. Print `switched STATUS` and LF. Write stdin to the new stream without sending FIN and copy the incoming bytes through EOF to stdout. Do not parse the apparent HTTP response inside the tunnel.

Only compatibility mode accepts a closing 2xx. Both reject a closing 103. The observer samples a withheld LF for 100 ms. This catches an observed early send or close and cannot exclude every possible race. The [decision model](../tla/Connect.tla) maps five altered decisions to these cases.

### Scope the close exception

This optional profile is for clients with a [known-proxy exception](../spec/CONNECT.md) on CONNECT. An implementation that always honors `close` should leave it untested. Run it independently or set `"closePolicy": ["./client", "--handoff"]` and pass `--require-close-policy-for NAME`.

```sh
python conformance/close_policy.py -- ./client --handoff
```

Use the [scripted handoff format](#transfer-a-client-connection). For `compat-connect` and `compat-upgrade` enable the exception on the public connection and call the same methods as `connect` and `upgrade`. Do not prefilter headers in the adapter. A closing response can grant ownership only on a successful CONNECT with the option enabled. An ordinary informational response containing `close` must end this attempt even when the supplied bytes include an otherwise acceptable final reply.

The [observer](close_policy.py) crosses 500 status codes with two intents, two settings and two read widths. Each 101 selects a matching layer. A closing 103 precedes a valid final reply, so skipping it is observable. Another 80 schedules exercise mixed case, repeated fields, lookalike tokens, framing fields and malformed options. The receiver checks ownership, the outbound request, prefix delivery and successful read counts. Lean independently compares 2,000 status decisions before varying read widths. [TLC](../tla/ClosePolicy.tla) maps four altered decisions to these same schedules.

The report lists `closePolicies` and `tunnels` separately. Check `passedClosePolicySchedules` and `passedTunnelSchedules` for 4,080 and 50 per participating client. Neither count is included in the ordinary handoff subtotal.

### Transfer a client connection

A client can accept a tunnel and still lose the first byte. Give the HTTP reader `HTTP/1.1 200 OK\r\n\r\n` followed by bytes `00 ff` in answer to CONNECT. The head ends at byte 19. In the table, each transport read supplies as many bytes as fit, up to its width.

| Width | Fetched when the client hands off | Already buffered | Still on transport | New owner's input |
|---|---:|---|---|---|
| 1 | 19 | empty | `00 ff` | `00 ff` |
| 2 | 20 | `00` | `ff` | `00 ff` |
| 21 | 21 | `00 ff` | empty | `00 ff` |

Run the [handoff observer](handoff.py) with a fresh duplex test transport per input line. This check covers a bodyless single-offer client. It needs no real destination.

```sh
python conformance/handoff.py -- ./my-client --handoff
```

Read `OP WIDTH INPUT_HEX` from stdin. Return EOF after the input. A dash denotes zero bytes. Limit each read to `WIDTH`, the receiving buffer and the remaining input. These short cases assume the reader has space for the requested width. Set the interim limit to one. Use `Host: origin.test:443` and the following requests with no additional fields or body.

| OP | Request line | Additional fields |
|---|---|---|
| `connect` | `CONNECT origin.test:443 HTTP/1.1` | None |
| `upgrade` | `GET /chat HTTP/1.1` | `Connection: Upgrade` and `Upgrade: chat/Ab` |
| `bare` | `GET /chat HTTP/1.1` | `Connection: Upgrade` and `Upgrade: chat` |

Record the fetched count at the decision. If a handle survives, verify that a second HTTP operation fails locally. If the call takes ownership, show that the compiler rejects use of the old handle. On success, dispose any remaining HTTP client, write `00 ff` through the new owner and read the stream to EOF in small pieces. Check that the transport closes exactly once when the owner disposes it. On refusal or incomplete input, require no owner, no opaque write and a retired connection.

Print `STATUS FETCHED PAYLOAD_HEX WRITES_HEX` per line. Use `failed` for refusal and `-` for an empty payload. Include the entire outbound request and any opaque bytes in `WRITES_HEX`. A successful switch to an empty stream still has a status and emits the two bytes. Only a rejected switch has no owner. See the [C#](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/HandoffProbe.cs), [Blood](https://github.com/davidfowl/wirelab/blob/main/tests/library/blood/handoff.blood) and [native Rattle](https://github.com/davidfowl/wirelab/blob/main/src/rattle/checks/handoff.rs) adapters.

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives CONNECT success precedence over framing fields. [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires a compatible Upgrade selection. This profile chooses a single layer, refuses a close option, and closes on refusal. The observer runs 3,805 schedules per client.

| Cases | What to check |
|---|---|
| 841 boundary and refusal schedules | Every truncation before four successful heads end, each read width through a binary suffix, deliberate refusals and an empty stream. |
| 1,000 status schedules | Send each status from 100 through 599 once per intent. A 1xx other than 101 precedes a successful final head. Every final GET response advertises the offered layer. Only 101 transfers ownership for GET. |
| 1,964 [field schedules](#check-the-same-upgrade-fields-in-both-roles) | Compare each 101 selection to the same list interpreted as a GET offer. |

Try replacing the CONNECT upper bound with `status < 299`. The first group missed this change in Blood. The second group reports `status.connect.299`. [HandoffStatus.lean](HandoffStatus.lean) independently computes the expected final decision from the intent and code using the candidate gate. Run `python conformance/check.py --lean` to compare all 1,000 answers. This comparison assumes the fields match the schedule and leaves actual parsing to the adapter checks.

In CI add `"handoff": ["./my-client", "--handoff"]` beside `adapters` and pass `--require-handoff-for NAME`. The report lists `handoffs` separately. A missing adapter stays untested.

To check a new decision, copy [HandoffAdapter.lean](HandoffAdapter.lean) and replace `gate` with your rule. Prove `refines` in both directions. As a control, try returning false for every Upgrade. The positive direction must fail even if every refusal test passes.

```sh
cp conformance/HandoffAdapter.lean MyHandoff.lean
python conformance/check.py --handoff-adapter MyHandoff.lean
```

The inputs are CONNECT intent, status, close option, Connection nomination of Upgrade, protocol selection state and presence of either framing field. [HandoffDecision.owner](../lean/HandoffDecision.lean) connects state 1 to exactly one matching layer across arbitrary field lists, then connects authorization to the bytes the next reader owns. Your parser must still produce those classifications and your transport must preserve the suffix. Document how you link your actual decision to the Lean function. A handwritten model alone leaves that link open.

[HandoffReads.ownership](../lean/HandoffReads.lean) accounts for the prefix drained by the application, the bytes still buffered and the bytes yet to arrive. It assumes a valid field block and an authorized switch. The [Switch model](../tla/Switch.tla) explores three request intents, five response classes and two opaque bytes, with weak fairness of work as a whole. TLC checks 372 states. The discard mutation can finish with no payload. The checker maps that failure to `switch.discard` above and removes `Exact` to show why checking completion alone misses it. None of these checks proves an adapter faithfully reports ownership.

### Transfer a server connection

The HTTP handler decides whether to switch. The new protocol can start only after the server writes and flushes the entire switching response. To make that ordering observable, give the [server observer](server_handoff.py) a duplex test transport with a separate flush operation.

```sh
python conformance/server_handoff.py -- ./my-server --server-handoff
```

Start a fresh connection for each line of stdin. Read `MODE WIDTH INPUT_HEX`, using `-` for empty input. Each transport read returns the smaller of the requested size, WIDTH and the remaining input, followed by EOF. Enable persistent connections with room for another request. Configure CONNECT for `origin.test:443` and GET Upgrade for `chat/Ab`. Use the library's own parsing and eligibility checks. Have the handler accept an eligible CONNECT with 200 or an eligible Upgrade with 101, adding `X-Accept: yes` to either. Return 403 with zero content length otherwise. Malformed heads and invalid CONNECT requests can fail before dispatch. The [C#](https://github.com/davidfowl/wirelab/blob/main/tests/library/csharp/ServerHandoffProbe.cs), [Blood](https://github.com/davidfowl/wirelab/blob/main/tests/library/blood/server_handoff.blood) and [native Rattle](https://github.com/davidfowl/wirelab/blob/main/src/rattle/checks/server_handoff.rs) adapters show how to instrument each transport API. Blood uses a flush callback for buffered transports and sends directly on TCP.

| MODE | Behavior |
|---|---|
| `accept` | The owner writes hex `00ff`, flushes and reads opaque input in pieces of at most three bytes through EOF. |
| `decline` | The handler returns an empty 403 even when eligible. |
| `write-error` | Record the first seven bytes of the switching response and fail the write. |
| `flush-error` | Record the complete response head and fail its flush. |
| `owner-error` | Fail on entry to the owner before any opaque I/O. |

Print `CALLS OWNERS FETCHED COMMITTED INPUT_HEX OUTPUT_HEX` once per line. The first two counts measure HTTP handler and protocol callback entries. At callback entry record cumulative bytes fetched from the transport and bytes successfully flushed. With no callback report `-1 0` for those positions. Finish with opaque bytes delivered to the owner and **all** captured output, using `-` for empty buffers. A failed switch cannot append a second HTTP response. The first 1,234 schedules include a suffix that looks like a second request, every read width for five accepted heads, truncated heads and failures on both sides of the switch.

Another 288 cases vary method (CONNECT, GET, POST), closure, Expect, framing, Host, Connection nomination and protocol membership. **An empty decoded body can still have framing.** With the matching GET offer, no length permits a switch, while a zero chunk completes an ordinary HTTP request. For this profile the handler returns 403 on an ineligible GET or POST. Send exactly `HTTP/1.1 100 Continue\r\n\r\n` first if that request has Expect and a fixed or chunked body. Ineligible CONNECT gets 400 before dispatch and before Continue. These are local admission and application choices. A different destination and disabled CONNECT have separate rules.

Run `python conformance/check.py --lean` to compare the [288 final status decisions](ServerHandoffStatus.lean) with the adapter proven against the portable rule. The observer checks the actual interim responses and callback entries independently. A complete run has 3,486 server schedules per implementation including the [shared field checks](#check-the-same-upgrade-fields-in-both-roles).

In CI set `"serverHandoff": ["./my-server", "--server-handoff"]` beside `adapters` and pass `--require-server-handoff-for NAME`. Missing commands remain untested under `serverHandoffs`.

Copy [ServerHandoffAdapter.lean](ServerHandoffAdapter.lean) and replace its gate with your server's decision. The eight inputs are CONNECT, GET, closing or last request, Expect, positive content length or any transfer coding, destination match, Connection nomination and offered protocol membership. Validate the head and authority first.

```sh
python conformance/check.py --server-handoff-adapter MyServer.lean
```

[The theorem](../lean/ServerHandoff.lean) composes the gate with application consent, write and flush outcomes and a well-formed field boundary. It relates the bytes already fetched to the bytes read later across arbitrary splits. A handwritten adapter leaves a gap to the binary. Even a proof of a compiled gate still takes I/O outcomes as inputs. Measure those at the callback.

### Check the same Upgrade fields in both roles

Send the same fields first in a bodyless GET and then as the selection in an unframed 101. Assume a persistent connection with `Connection: Upgrade`. Our application supports one layer, `chat/Ab`. The protocol name ignores ASCII case and the version matches exactly.

| Field values in wire order | What the server does | What the client does |
|---|---|---|
| `ChAt/Ab` | Switch | Switch |
| `chat/ab` | Dispatch and decline | Refuse the channel |
| `other, chat/Ab` | Select chat | Refuse the extra layer |
| `chat/Ab` and then `chat/Ab` | Select chat | Refuse the duplicate layer |
| `chat/Ab` and then `other/` | Reject before dispatch | Refuse malformed syntax |

[RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) distinguishes an offer from the layers selected. The one-layer limit and the 403 fallback are application policy. [§5.6.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2) requires ignoring a reasonable number of empty list members. We allow 16 across all Upgrade lines. An empty member at the end of a line still counts.

The [generator](upgrade_fields.py) constructs 334 lists with known answers. It tries every grouping of up to three empty, matching and other members, quota boundaries, version and syntax variations, and every visible ASCII byte inside a name and a version. Each [client](#transfer-a-client-connection) and [server](#transfer-a-server-connection) observer runs them one byte at a time and in one read.

Place the valid `Connection` field in every gap before, within and after the Upgrade lines while preserving their order. The 334 lists give 982 layouts and 1,964 schedules per role.

[RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) makes order among differently named fields insignificant. [UpgradeMember.delivery](../lean/UpgradeMember.lean) proves the projection onto just the Upgrade lines for any number of successful nominations, assuming each preserves the summary and quota. A useful control is to reset those two values when reading Connection. Check `fields.list.m.0.at1 width=1` as well as the original `fields.list.m.0 width=1`. The JSON report identifies the shared generator by `upgradeFieldsSha256`.

To check your reader, copy [UpgradeAdapter.lean](UpgradeAdapter.lean) and replace `UpgradeCandidate.read`. The function consumes one raw field value after the colon, a supported protocol, the previous summary and the remaining empty-member allowance. Prove `refines` for **every incoming state**. Run the following from the extracted kit, substituting your file for the sample.

```sh
python conformance/check.py --upgrade-adapter conformance/UpgradeAdapter.lean
```

[Lean](../lean/UpgradeFields.lean) composes your reader over arbitrary lists of field lines. Replacing an adjacent pair with one comma-joined value must preserve the summary, remaining allowance and rejection. The proof connects the result to both [server](ServerHandoffAdapter.lean) and [client](HandoffAdapter.lean) decisions. Pass `--server-handoff-adapter` and `--handoff-adapter` to supply your own gates. The [oracle](UpgradeOracle.lean) receives the raw octets for each list without the expected answers. It computes both decisions for comparison with the generator.

The [sample adapter](UpgradeAdapter.lean) searches for the first slash. The [reference grammar](../lean/UpgradeFields.lean) splits at every slash. Why can these agree on `chat/Ab/c`? The first reader must validate **all** of `Ab/c` as a token. The second slash fails that check. [UpgradeMember](../lean/UpgradeMember.lean) proves agreement for arbitrary input, including an empty name or version. To use a different token predicate, supply a proof that it agrees with `FieldWire.tchar` on all 256 byte values. The comparison folds ASCII case for the name and keeps the version exact.

Try the [weaker contract](UpgradeControl.lean) that always starts with 16. A reader that resets the allowance at the start of each field satisfies it. The two lines below contain eight and nine empty members. The reset reader accepts them and rejects their comma-joined equivalent. Both observers must reject this reader at `fields.empty.17.split width=1`.

```http
Upgrade:,,,,,,,
Upgrade:,,,,,,,,,chat/Ab
```

The model starts after field identification. It assumes correct extraction of ordered values and Connection nomination. Proving your Lean adapter still leaves the link to your executable, so run the two observers on the binaries you plan to ship.

### Uploads with simultaneous responses

The `duplex` profile calls the same adapter with `duplex POST`. Send one ordinary POST to /1 with Host, Content-Length and 8 MiB of content. Octet `i` is `i mod 251`, counting from zero. Omit Expect, Connection and Transfer-Encoding. Use the library's ordinary send API. After its normal stdout response record, append `ready\n` or `closed\n` based on the library's permission to send again. A failed exchange must exit 1 with empty stdout.

Each of **seven schedules** starts by reading the head and verifying 65,536 request bytes. The origin then sends the literal `before` bytes in [cases.json](cases.json).

| Schedule | What happens next | What the client must do |
| --- | --- | --- |
| stall | A complete 413 is available. The origin stops reading and keeps the socket open. | Return that response and retire the connection within the harness timeout. |
| stop | A 103 and a 413 head arrive. The origin withholds `full` until it sees FIN. | Stop the upload on the error head, receive the four bytes and retire the connection. |
| short | The origin waits for FIN, sends only `ful` and closes its write side. | Report failure without publishing a partial response. |
| hint | After 103 the origin reads the remaining upload and sends 200. | Finish the upload and allow reuse. |
| redirect | A 303 head and a chunk arrive, then as in early-ok. | As in early-ok. |
| unavailable | A 503 head arrives. The origin withholds `full` until it sees FIN. | As in stop, without a 103. |
| early-ok | A 200 head and a chunk arrive before the origin finishes reading. It withholds the final chunk until the upload completes. | Finish both messages and allow reuse. |

The observer requests an 8 KiB receive buffer. For the three FIN checks it reads at most 8 KiB per millisecond and requires a strict prefix. This gives the reader a chance to run before the origin drains the upload. Exact queued byte counts depend on scheduling and OS buffers. A host that can queue the entire upload cannot demonstrate this precondition. The stalled case avoids a race with the origin draining the body. Also test a deterministic suspended writer, including cancellation and a write failure after a successful response. Verify that every send waits for the last use of caller memory.

### Waiting for 100 Continue

The `expect` profile invokes the client library adapter with `expect POST /1`. Send the same five bytes as `sections`, without the X-Test fields. Enable the library's 100-continue option. Configure a **one-second** wait and **16** informational responses per request. Append the same permission record as `duplex`. Exit 1 with empty stdout on failure. Run all **13 schedules** or isolate a single observation.

```sh
python conformance/run.py --port 0 --case expect.partial expect -- ./my-client '{port}'
```

| Cases in [cases.json](cases.json) | What the origin observes |
| --- | --- |
| grant, silent, hint-timeout | A hint leaves the client waiting. A complete 100 or quiet timeout releases exactly five bytes. A late or duplicate 100 cannot replay them. |
| partial, eof | Withhold the last LF of a grant for 1.2 seconds. The client waits for it. EOF during a head fails. |
| refusal, early-ok, short | A final response before release suppresses the body and ends reuse, including on 200. The 417 can wait for FIN before sending its content. A truncated reply cannot be published. |
| last-grant, no-budget, shared-budget | Fifteen hints and one grant fit. A seventeenth informational response fails on either side of release. A final response still fits. |
| closing-grant, unexpected-switch | A closing 100 or unexpected 101 ends this exchange without sending content. |

Each step either sends literal bytes, checks for silence, reads the exact body, waits for FIN or ends origin input. The observer uses an unbuffered reader so an eager body cannot hide behind the head. The quiet cases check the first 750 ms and wait for content within the harness timeout. They cannot pinpoint the deadline or tell exactly when a local read began. Use a controllable clock to test your timer and cancellation races. A one-second wait, the interim limit, waiting through a partial head and declining automatic replay are profile choices.

## 2. Connect each rule to evidence

| Case | Source and observable invariant | Reusable evidence and its boundary |
| --- | --- | --- |
| fields.* | [RFC 9110 §§5.3 and 7.8](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) govern combining field lines and selecting protocols. | [UpgradeFields.combine and roles](../lean/UpgradeFields.lean) cover field values and the quota across lines. They assume field identification and nomination. |
| server.chunk-trailer-reuse, client.short-trailer | [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires a complete trailer section. The suffix belongs to the next message. | [TrailerBody.complete](../lean/TrailerBody.lean) and [InterruptedTrailers.everyCut](../lean/InterruptedTrailers.lean) cover the modeled encoding. [Reuse](../tla/Reuse.tla) distinguishes the zero chunk from the final blank line. |
| storage.echo-boundary | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) require the full content. Staging and allocation are local decisions. | [BodyStorage.exact and segmented](../lean/BodyStorage.lean) prove copy order and independence from unused bytes under the full-block assumption. The same file gives an optional growth policy. |
| server.fixed-binary-reuse, client.short-fixed, stream.fixed | [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) require the exact declared size. | [StreamLength.exact](../lean/StreamLength.lean) applies to completed fixed-length writes. The receive side needs its own evidence. |
| stream.short, stream.over, stream.tail-short | [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) governs incomplete messages. Keeping a local length promise with trailers and retiring on a failed write are API policies. | [StreamCommit.exact and overrun](../lean/StreamCommit.lean) characterize completion and show that a later write cannot repair an overrun. |
| stream.head, stream.head-fixed | [RFC 9110 §9.3.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.2) forbids HEAD content. | The response must leave the queued GET intact. The observer cannot tell if a suppressed producer ran. |
| stream.tail, stream.no-offer | [RFC 9110 §10.1.4](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.4) describes trailer willingness. | The profile requires a TE nomination and an offer before sending optional metadata. |
| stream.chunked, stream.empty, stream.abort | [§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) gives zero a special role. An aborted producer cannot signal success. | [Writes.streamRoundTrip and interruption](../lean/Writes.lean) model segmented output. TCP completion and application cancellation are assumptions. |
| client.hints-head-chunks | [§9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) associates responses with requests. A 103 leaves HEAD outstanding. | [Outstanding.ordered](../lean/Outstanding.lean) assumes the caller classifies events correctly. |
| eof.* | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) orders framing decisions. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) distinguishes short content from a complete close-delimited reply. | [ClientBoundary](../lean/ClientBoundary.lean) separates delivery and reuse. [ClientEOF](../tla/ClientEOF.tla) distinguishes transport FIN from consumption and reported readiness from the next send. |
| client.reset-reuse, client-api.nonempty-reset | [RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6) prohibits content on 205. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) still determines the end of the response. | For the positive-length 205 the observer sends the entire response and withholds FIN. A client can reject at the head. An unread byte can lead to a TCP reset, accepted only on the final read for this case. Any successor byte, published response or wrong exit status fails. |
| client-api.sections | [RFC 9110 §§5.3 and 6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1) govern field order and trailer handling. | Separate sections are a local API choice. The observer checks the recorded order, including duplicates. |
| client.close-delimited, client-api.close | [RFC 9112 §§9.3 and 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) govern persistence and closure. A delivered reply can still end the connection. | [ClientReuse.exactly](../lean/ClientReuse.lean) characterizes reuse after one outstanding request. |
| duplex.stall, duplex.stop, duplex.short, duplex.hint, duplex.early-ok, duplex.redirect, duplex.unavailable | [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) recommends monitoring for errors. Stopping on every concurrent 4xx and 5xx is a stricter local policy. | [UploadPolicy](../lean/UploadPolicy.lean) separates delivery from reuse. [Duplex](../tla/Duplex.tla) checks bounded interleavings. The early 200 case goes beyond this model. |
| expect.* | [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) permits a finite wait. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) controls closure. | [ContinueWait.exactly](../lean/ContinueWait.lean) characterizes permission to start. [TimedContinue](../tla/TimedContinue.tla) checks races with the timer. |
| shutdown.* | [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) governs closure after signaling close. The stop gate and single deadline are host policy. | [Shutdown.lean](../lean/Shutdown.lean) characterizes the surviving exchanges. [ReadShutdown](../lean/ReadShutdown.lean) intersects host permission with the preexisting body deadline. Count dispatches at handler entry because even a perfect EOF can hide extra work. |
| pressure.progress | [RFC 9112 §§9.3.2 and 9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) cover response order and concurrency. Independent progress, the slot bound and queueing at capacity are local policies. | [Pressure](../lean/Pressure.lean) covers the paused interval. [TLC](../tla/Pressure.tla) explores recovery and disconnect. Real-time scheduling remains open. |
| admission.producer, admission.producer-abort | [RFC 9112 §§6.3 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8) distinguish completed from truncated output. Holding a charge until the producer finishes or fails is a local policy. | [BodyBudget.probes](../lean/BodyBudget.lean) characterizes the balance seen by consecutive probes. [Dispatch](../tla/Dispatch.tla) tests whether a release request can run. |
| admission.overlap, admission.release | [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) permits an immediate final response. [§15.6.4](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.4) describes temporary overload. Exact charging is local policy. | [BodyBudget.fits](../lean/BodyBudget.lean) assumes atomic debits and one release per live charge. [Admission](../tla/Admission.tla) tests what happens if a caller breaks those assumptions. |

## 3. Connect an implementation to a proof

### Check a framing decision before opening a socket

A useful first adapter is a function with three arguments. Ask the **actual framing selector** how it will find the next message. For example, an ordinary request and response without framing fields look similar. The request ends at the blank line. The response can run until EOF. One extra bit of context changes whether the next octet belongs to this message.

```sh
python conformance/framing.py --inputs > inputs.txt
./my-framing-adapter < inputs.txt > modes.txt
python conformance/framing.py modes.txt
```

Each input line contains three space-separated names. Map these to your implementation's internal types and print one result per line, in order. The [driver](framing.py) emits the full product in the order below, with length changing fastest.

| Input | Values | What the caller has established |
| --- | --- | --- |
| Role | `request response noBody handoff` | Ordinary request, ordinary response, response ending with its head, or approved protocol change. |
| Transfer-Encoding | `absent chunked other invalid` | Missing, ends in chunked, ends in another coding, or fails validation. |
| Content-Length | `absent valid invalid` | Missing, accepted decimal length including zero, or fails validation. |

Print one of `Empty Fixed Chunks Eof Switch Reject`. These name the boundary rule. A fixed length of zero still selects `Fixed`. Validate metadata and authorize upgrades separately. A `noBody` row returning `Empty` never grants permission to send a prohibited field. A `handoff` row assumes the application already agreed to switch. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) governs precedence. Rejecting conflicting framing fields on ordinary messages is the project's conservative choice.

The checker first reports any differing input by name and line number. It then translates only the enumerated observations to a Lean function. Lean checks the entire function against [Wire.decide](../lean/Policy.lean), including rejection of conflicting framing fields, absence of EOF on requests, HEAD boundaries and successful CONNECT handoffs. As a control, the checker changes the first observation to `Eof`. Lean must identify the request with both fields absent. A test of conflicting fields alone would miss that mistake.

**The theorem covers the observed table.** It assumes a faithful adapter. It cannot establish that real bytes map to the correct row, that the live path uses the selector, or that the parser obeys the chosen boundary. Pair it with `server.fixed-binary-reuse`, `client.hints-head-chunks` and `client.close-delimited`. Bind the decision to your build separately. See the [compiled selector example](https://github.com/davidfowl/wirelab/blob/main/lean/FramingBridge.lean).

The three project fixtures already export these rows. From a built checkout, compare all three at once.

```sh
dotnet src/csharp/bin/Release/net11.0/Direct.dll policy > dotnet.txt
src/blood/wire policy > blood.txt
src/rattle/bazel-bin/wire policy > rattle.txt
python conformance/framing.py dotnet.txt blood.txt rattle.txt
```

### Prove your transition rules

```sh
python conformance/check.py --lean
python conformance/check.py --adapter conformance/Adapter.lean
python conformance/check.py --client-adapter conformance/ClientAdapter.lean --reuse-adapter conformance/ReuseAdapter.lean
python conformance/check.py --upload-adapter conformance/UploadAdapter.lean
python conformance/check.py --continue-adapter conformance/ContinueAdapter.lean
python conformance/check.py --pressure-adapter conformance/PressureAdapter.lean
python conformance/check.py --tlc /path/to/tla2tools.jar
```

Lean 4.19.0 with Std suffices. The [sample adapter](Adapter.lean) defines a candidate debit operation. Replace it with a model justified by your implementation. Prove `Candidate.refines` for every remaining count and segment size. The checker specializes the shared exact-length and segmentation theorems to that candidate and reports axioms. It allows only propext, Classical.choice and Quot.sound in these conclusions. The derived `candidateCommit` theorem adds unknown lengths, producer failure and ignored errors. Map a failed write or producer abort to a failure event. Show separately that your code consults this result before ending a chunked response or dispatching another request. The same arithmetic also applies to admission. `candidateFits` shows that the debit succeeds exactly when all current charges plus the new charge fit. For a concurrent server, identify the atomic step that commits a charge. Relate every outstanding request to one charge and show how each completion or failure removes it. Review the adapter and extraction independently. A restatement of the specification can trivially pass.

As a negative control, replace `left < n` with `left ≤ n` in a copy. The proof must reject it because the last write can fit exactly. As a specification control, drop the final equality and try two one-byte writes against length three. Every debit succeeds, yet a receiver is still waiting. See [the .NET artifact check](https://github.com/davidfowl/wirelab/blob/main/evidence/check-stream-length.py) for a compiled example.

For a client, replace the state, initial state, transition and reuse query in [ClientAdapter.lean](ClientAdapter.lean). Prove `refines` against [Allowed](../lean/ClientReuse.lean) for all lists of events. The checker derives agreement with the independent outstanding-request queue and proves that appending another event before sending a new request rules out reuse. The `--lean` command also changes the bundled example to accept `.peerClose` as reusable. It requires Lean to refute the one-event example. An empty outstanding queue alone accepts that mistake.

Start each trace after taking one request. Classify a permitted informational reply as `info`, a complete persistent response as `final`, a complete closing one as `peerClose`, and failure including an exceeded interim limit as `fault`. A buffered unsolicited suffix is another event. A switch is outside this profile. Prove or test that the parser emits these events at the right boundaries and that the send path obeys the result. A successful model check alone says nothing about bytes still in a socket or a race with a second caller.

For uploads, replace [UploadCandidate.stop](UploadAdapter.lean). Prove its agreement with the two error classes for every validated status from 100 through 599, with and without a concurrent writer. Change `≥ 400` to `> 400`. The boundary at 400 must break the proof even though the socket examples use 413. The checker derives a no-further-writes result for the [Duplex transition model](../lean/Duplex.lean). The model assumes classified events and a write that honors the stop. A stopped upload may return a fully framed refusal. It cannot authorize reuse.

For Expect, replace [ContinueCandidate.gate](ContinueAdapter.lean) with the decision after a complete, validated head. Prove agreement for all status codes and remaining budgets. Try rejecting the final response when the budget reaches zero. Lean must reject that change. The derived theorem `continueStarts` covers arbitrary lists of modeled inputs. Map a closing 1xx, cancellation or broken head to failure before calling the decision. Supply the timeout event only at a quiet boundary while the exchange can still proceed. Check the mapping and the actual writes separately.

The TLC command needs Java and the jar pinned by SHA-256 in [check.py](check.py). The [configuration](../tla/Reuse.cfg) covers a producer, forwarder and consumer with zero through four abstract input events. Weak fairness applies to work as a whole. The normal model must finish with no deadlock or invariant failure. Three altered models finish early, reuse after one data event or ignore close. The checker requires the corresponding invariant failures. No network timing or unbounded queue behavior follows.

[RequestEnd.cfg](../tla/RequestEnd.cfg) checks 312 states of one client, one ordered forwarder and one server. The body has two fixed or five chunked events. A client that waits after the first byte keeps its send direction open. All other cuts end with EOF. Weak fairness of the finite work relation requires eventual publication. TLC catches premature reuse, stopping at the zero chunk, closing after every complete request and waiting for a withheld suffix. Omitting Useful admits the always-close version. The checker maps all four traces to TCP schedules.

[Admission.cfg](../tla/Admission.cfg) checks three peers with charges 2, 3 and 2 against capacity 4. Weak fairness applies to the finite set of work as a whole, including completion or failure. The normal model visits 469 states. The controls use an old balance, free capacity before output completes or leak it on abort. Drop the accounting invariant and the leaking model passes in 712 states. An upper bound alone permits a server to exhaust its own capacity. [Duplex.cfg](../tla/Duplex.cfg) uses four upload units and a one-unit window. Weak fairness applies to work as a whole. TLC checks progress and safety over 80 states. A serial writer deadlocks before seeing the 413. A late writer sees it and deadlocks waiting for content. Two more controls stop on a hint or publish truncated input. The [Lean progress argument](../lean/Duplex.lean) covers arbitrary positive windows and finite upload sizes given continued work. These models assume an acting peer and exclude transport cancellation and the synchronization of a compiled implementation.

[TimedContinue.cfg](../tla/TimedContinue.cfg) uses two ticks, two interim slots and seven origin scripts. A 200 waits for an upload, a 417 can arrive independently and the timer can expire during a head. With weak fairness for work as a whole, TLC finds 120 states and checks progress, deadlock, single release, the deadline and release reasons. The four controls send again after a late grant, fire inside a partial head, send on 103 or reset the timer on 103. Replay the first three with `expect.silent`, `expect.partial` and `expect.grant`. The deadline control needs a local clock test for precise replay. The model ends on a final head or quota failure. It assumes the origin finishes each started head and omits real time and body framing.

For output pressure, replace the grant condition in [PressureAdapter.lean](PressureAdapter.lean). Assume B has a spare slot and finite work, and that A stops consuming bytes. The scheduler can prefer A until its remaining output fits or the available send window fills. At that point B must be able to advance. [Pressure.enabledIff](../lean/Pressure.lean) proves that this condition is necessary and sufficient to avoid a stuck pending state in this model. Given continued work, the checker derives a bound of `min(size, window) − queued + remaining` abstract steps. Try `Pressure.serial` as the gate. When the window is smaller than the output, the stalled state has no step. Relate actual locks, queue ownership and dispatch to the model separately. The bound excludes scheduler delays, competing arrivals and retries.

[Dispatch.cfg](../tla/Dispatch.cfg) starts with a three-byte reservation against four bytes. One request can use another event loop. The rest share the waiting producer's loop. With weak fairness for work as a whole the normal model visits 20 states. Blocking the loop or refusing a zero-byte request at zero capacity deadlocks. Early release, a leak after abort and a double return break the expected decisions. Drop the check for an extra grant and the double return passes in 20 states. The Lean checker derives `candidateProbes` from your debit rule. A refusal for n+1 followed by a grant for n identifies exactly n free bytes. Granting n followed by refusing one also works. Both arguments assume no unrelated changes, one correct debit per grant and refusals that leave capacity unchanged.

[Pressure.cfg](../tla/Pressure.cfg) leaves two slots after accounting for the other live clients. With four units left to send, one unit of window and weak fairness for work as a whole, [TLC](../tla/Pressure.tla) visits 28 states. A serialized dispatcher and a slot leaked on abort each deadlock. Early publication breaks response order. Overbooking breaks capacity. Omitting capacity lets the overbooking model pass in 58 states. Replay with `pressure.progress` and a slot count. The model abstracts completion as draining the ordered output. The observer does not require C's bytes to wait for A's application to read the last byte.

[Recovery](../tla/Recovery.tla) separates peer disconnect, cleanup and release. Run the same TLC command to check both disconnect orders, the cleanup rule, the capacity bound, independent admission and progress. The missing release trace selects a two-disconnect schedule in `pressure.progress`. [Pressure.Recovery](../lean/Pressure.lean) proves slot counts and constructs a refill schedule for arbitrary finite lists of slot states. Neither check observes internal cleanup in a running listener.

[Startup](../tla/Startup.tla) checks admission before the first request. For one to eight slots the caller either serves the last slot or monitors shutdown. A failed worker launch must unlock the gate with readiness false, let existing children exit and join them all before reporting failure. The shortest deadlock keeps the gate locked after one child launches and the second fails. Replay that ordering by denying the second worker stack in a host test. [Pressure.Startup](../lean/Pressure.lean) gives the success and failure sequences for arbitrary pool sizes. Both models assume runnable children. A TCP handshake can succeed in the kernel backlog before a worker enters accept.

[Writers.cfg](../tla/Writers.cfg) starts with three pending writes and two ticks of grace. Weak fairness applies to work as a whole. The baseline reaches 206 states. Five changes serialize writers, credit the wrong reader, cancel other writers on completion, extend grace or report stop early. Removing `Independent` allows the serialized implementation to pass in 130 states. The model treats finishing as one step. It does not model TCP buffering or guarantee that a client can read a given number of bytes in one second.

[ClientEOF.cfg](../tla/ClientEOF.cfg) starts after a complete final head. An origin intends two bytes and sends zero, one or both. An orderly FIN or a read failure can arrive before the queued prefix has been consumed. The client decides what to publish, reports readiness and attempts the next request. TLC checks 86 distinct states with weak fairness for work as a whole. Seven changes skip unread bytes, accept a short reply, wait for a withheld FIN, send after failure, retire every connection, misreport readiness or convert a read failure into EOF. Removing `Reported` lets false readiness pass. Removing `Published` lets the failed read produce a successful response. The checker maps the latter trace to [the controlled 19-byte prefix](#distinguish-a-read-error-from-eof).

## 4. Add a rule without changing the candidate

1. Write a stable case ID, RFC references, the observable obligation and any stricter local policy in a copy of [cases.json](cases.json). Use `--vectors path/to/cases.json` before the profile to run it. Each JSON character U+0000 through U+00FF represents exactly one octet. Use escapes for binary data. Each server `data` is the literal wire body, including chunk framing. The client `stdout` is the decoded application record.
2. Include a successful exchange, a boundary case and a failure. Check the exact successor or EOF. Keep expected bytes independent of the candidate's encoder. Add a test in [test_runner.py](test_runner.py) showing that the observer rejects incorrect output.
3. State the invariant over inputs beyond those examples. Write down what is assumed about the caller, transport, time, intermediaries and ownership. Weaken one requirement, then break one implementation decision separately. Record what escapes each check.
4. Save the revision, artifact hashes, profile, command, JSON results, proof assumptions and uncovered paths. A skipped profile is an open obligation. Repeat the same observations against a second independent implementation.

Use `python conformance/check.py --export kit.zip` to create a deterministic source archive including the runner, vectors, observer controls, Lean sources, TLA+ models and the listener reporting scenario. It excludes compilers, the TLC jar and server binaries.

## 5. Check the kit away from the checkout

Run from the repository root with Lean on PATH and TLC_JAR set to the
absolute path of the pinned jar. Use a fresh directory so a file left
from another export cannot hide a missing dependency.

```sh
kit=$(mktemp -d)
python conformance/check.py --export "$kit/kit.zip"
python -m zipfile -e "$kit/kit.zip" "$kit/source"
(
  cd "$kit/source" || exit 1
  python conformance/test_runner.py &&
  python conformance/check.py --lean --tlc "$TLC_JAR"
)
```

The package test compares the model and configuration bytes in a new
ZIP with the files used by the TLC driver. It caught the omission of
both Forward files when we replayed the old export list (#336).
Running the extracted kit also exercises the observer imports, Lean
adapters and expected counterexamples. These checks qualify the kit.
A server still needs its own adapter and live runs.
