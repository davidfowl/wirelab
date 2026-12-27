# Is WireLab C# faster than Kestrel?

**For 64 KiB stored replies, yes in this test. For 3 bytes, there is
no reliable throughput lead.** The minimal Kestrel app used less CPU
for small replies in both paired comparisons. The old 2.37× throughput
gap at 64 KiB included a full-payload hash on every Kestrel GET.
WireLab still led after removing that work and bypassing route binding,
but the size of that historical gap overstates what we know about the
two engines.

[72 fresh processes](trials.jsonl) completed **2,160,000 measured GETs**
plus 900,000 warmups on Linux loopback with four senders. No body,
length or status check failed. Short windows include JIT activity.
These results cannot establish steady-state capacity.

## What changed with a matched .NET host?

[The second comparison](dated/) used one executable with tiering
disabled, the same close policy and two launches per server in every
round. Stock WireLab used less CPU than terminal Kestrel in 6/6 rounds
at both sizes. Both WireLab copies beat both Kestrel copies on GET/s
in all six 64 KiB rounds and three short-reply rounds. For the
three-byte reply with Link fields Kestrel allocated 222 managed bytes
per GET against 672 for WireLab. Reusing formatted Date bytes did not
clear the CPU threshold. Keep direct formatting.

The two experiments have different handlers, compilation settings and
connection lifetimes. Keep the small-response CPU reversal visible.

## What if the path and Host change?

[One prior target and Host](reuse/) saved 98–102 managed bytes per
repeated GET and 46–47 when alternating one field at a time. CPU
improvement cleared the comparison rule in only one of six rounds
per size on repeats and zero on changes. Even with reuse, the small
repeated response allocated 450 bytes against Kestrel's 178.
Both stock launches beat both Kestrel launches on throughput in
6/6 large rounds on repeats and only 3/6 when changing fields.
The host here checks both values and omits the earlier Link fields.
We kept the reader unchanged.

## What does one selected field cost?

[The shipping C# APIs](fields/) give an application a choice.
On a 50-field GET, median managed allocation fell from 5,257 B
with full capture to 574 B selecting one name and 483 B using a
synchronous borrowed endpoint. Terminal Kestrel used 4,170 B with
all fields accessible. On the short case Kestrel used only 179 B
against 415 B even for the borrowed path. No CPU comparison cleared
all five rounds. Keep the application lifetime and required fields
in the comparison.

The ordinary 50-field request gave every custom field the same
value. A handler selecting the wrong neighbor still passed. The
[additional probes](fields/#when-correct-bodies-hide-incorrect-selection)
separate those values and check ordering on a reused connection.

<a id="the-closest-current-comparison"></a>

## The stored GET comparison

Each line below is a separate run label over six rotations. Percentages
are medians of within-round WireLab / terminal Kestrel ratios minus one.
Lower CPU and p99 are better. Higher throughput is better.

| Body | WireLab label | Server CPU/GET | Lower CPU rounds | GET/s | Higher throughput rounds | p99 |
|---|---|---:|---:|---:|---:|---:|
| 3 B | Default | +19.7% | 3/6 | +17.3% | 3/6 | +1.3% |
| 3 B | Same binary again | +52.3% | 1/6 | −20.2% | 1/6 | +48.3% |
| 64 KiB | Default | −32.2% | 5/6 | +35.5% | 4/6 | −13.0% |
| 64 KiB | Same binary again | −32.5% | 5/6 | +29.1% | 5/6 | −13.9% |

The second WireLab run shares each round's Kestrel reference. The
rows are dependent. Keep the [10% tie range](../targets/) and check
the repeat before interpreting a win. The two WireLab runs alone
differed by +30.8% paired throughput at 3 B. At 64 KiB they tied for
CPU (+6.9%) and throughput (−9.0%) but differed by +33.9% on p99.
**No dependable tail win.** In round six at 64 KiB the two identical
builds used 400 and 168 µs/GET against Kestrel's 284. Both trials stay
in the result. The range across six rounds is too wide for a capacity
promise or a precise forecast of the speedup.

### What changes the result?

* **Validator.** Removing the ETag from the same Kestrel route cut
  paired 64 KiB CPU by 31.6%, lower in all six rounds. Bypassing
  routing and the result helper then saved another 11.4% against
  plain, lower in four rounds. Do not add percentages or assign the
  whole saving to hashing. The handler and response fields change.
* **Linux transport.** The portable C# path tied terminal Kestrel at
  64 KiB on CPU (−7.5%) and GET/s (−1.5%). Both WireLab default runs
  used less CPU than portable in five rounds, by paired medians of
  36.8% and 24.0%. This implicates transport selection. It does not
  separate scheduling from gather writes, JIT or buffer management.
* **Small replies.** Terminal Kestrel used 100 µs/GET versus 136 and
  135 on WireLab by standalone medians. Tiered JIT thread CPU was 18
  versus 41 and 52 µs/GET. That is comparable to the size of the gap.
  We cannot charge it to HTTP parsing or recover a steady-state result
  by subtracting compiler time.

### Process and client measurements

These are standalone medians, so dividing columns can disagree with
the paired table. CPU and summed runnable waits are µs per checked GET.
PSS is the final process sample in MiB. p99 is the median of the six
driver p99s in ms. [Replay](replay.py) also shows per-pair ranges,
reconnects and the tiered compilation thread.

| Body | Host | GET/s | Server CPU | Driver CPU | Server wait | Driver wait | p99 | PSS |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 3 B | Kestrel original | 8,494 | 164 | 72 | 79 | 73 | 3.76 | 71.2 |
| 3 B | Kestrel plain | 8,946 | 123 | 66 | 74 | 71 | 3.63 | 66.7 |
| 3 B | Kestrel terminal | 11,988 | 100 | 55 | 51 | 54 | 3.07 | 52.3 |
| 3 B | WireLab | 10,951 | 136 | 60 | 34 | 53 | 3.49 | 50.3 |
| 3 B | WireLab repeat | 10,981 | 135 | 64 | 30 | 55 | 4.35 | 53.1 |
| 3 B | WireLab portable | 11,550 | 141 | 58 | 60 | 59 | 3.84 | 55.9 |
| 64 KiB | Kestrel original | 3,558 | 477 | 149 | 209 | 164 | 6.93 | 72.4 |
| 64 KiB | Kestrel plain | 5,147 | 310 | 106 | 135 | 116 | 5.57 | 63.7 |
| 64 KiB | Kestrel terminal | 6,006 | 279 | 100 | 115 | 111 | 4.81 | 56.5 |
| 64 KiB | WireLab | 7,670 | 187 | 88 | 63 | 91 | 4.21 | 43.2 |
| 64 KiB | WireLab repeat | 7,573 | 188 | 90 | 54 | 80 | 3.98 | 44.1 |
| 64 KiB | WireLab portable | 5,875 | 249 | 118 | 107 | 118 | 5.11 | 40.3 |

### Decisions for the next change

1. Keep the direct large-array write. Measure watch scheduling and
   gather writes independently by holding one fixed while switching
   the other. Count partial writes and actual flush stalls with a slow
   reader. Preserve the end-to-end write deadline.
2. The [matched host](dated/) and [value reuse check](reuse/)
   leave substantial allocation in small responses. Profile the
   request objects and header collection separately. Separate startup
   from warm code on dedicated capacity. Keep the 10,000-connection
   quiet check and require changing traffic before adopting a cache.
3. Keep the original validator fixture for conditional HTTP behavior.
   Use separate minimal hosts for performance claims. No shipping
   defaults, release thresholds or nightly workloads changed here.

## Protocol and experiment before measurement

Revisit the four-sender [scale](../) GET for 3 bytes and 64 KiB on
Linux. Each fresh process stores the same bytes via PUT, then serves
a fixed path over four persistent connections. Preserve the driver’s
status, framing (RFC 9112 §6.3), byte and reuse checks. A normal GET
in this workload contains no conditional request fields. An ETag is
optional here (RFC 9110 §8.8.3). The controls below are benchmark
applications only. They make no claim about conditional GET behavior.

Compare the original Kestrel application, the same Results.Bytes route
without computing an ETag, and a terminal RequestDelegate retrieving
the same dictionary value and writing the known length and bytes
directly. Compare WireLab to a repeat of itself and the same build
with its documented portable socket switch. Keep the same framework
runtime, server GC, request path and payload for each size. Check
server CPU and driver scheduling separately. Report changes within
rounds, the control spread and the existing scale tie range. No result
identifies a pure parser cost. No upstream engine is modified.

## What happens to one GET?

The source review follows [Kestrel at the repository pin](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel)
and [WireLab C# at 3a5fdfa6](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Server.cs). The benchmark loads the
installed ASP.NET Core 11.0.1 framework. Its Kestrel.Core informational
version names d203efbcc95e6e682202de9bfe890a1bfd20a3f9. Keep that
distinction when attributing a cost to a source line. I read the
upstream tests linked below. I did not run them or rebuild Kestrel.

```mermaid
flowchart LR
  subgraph K["Kestrel · terminal application"]
    K1[Socket receiver] --> K2[Input pipe] --> K3[HTTP/1 parser]
    K3 --> K4[Hosting and delegate] --> K5[Output pipe] --> K6[Socket sender]
  end
  subgraph W["WireLab · Linux store"]
    W1[Socket readiness] --> W2[Connection buffer] --> W3[HTTP/1 parser]
    W3 --> W4[Handler] --> W5[Head and stored bytes] --> W6[Socket send]
  end
```

Arrows show ownership and data flow. They do not count thread switches,
allocations or system calls. Both stacks can finish work synchronously.

### 1. Accept, schedule and resume

**Kestrel** starts its [transport loops](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketConnectionContextFactory.cs#L88-L103)
before the [dispatcher](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/ConnectionDispatcher.cs#L27-L69) registers
the connection and queues its application. This work happens once per
connection. A keep-alive request does not repeat the accept dispatch.

The [factory](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketConnectionContextFactory.cs#L36-L80) rotates
connections over queue settings. Each has a memory pool, a sender pool
and pipe options. Normally the application side uses the thread pool.
The transport side uses an [IOQueue](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/IOQueue.cs#L18-L64)
when queues are enabled. One pool work item drains many callbacks,
then rechecks after dropping ownership. That amortizes queueing and
limits parallelism within a queue. There is no dedicated OS thread
per queue. The actual socket completions are a different layer.
The factory passes the inline sender scheduler to the
[receiver too](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L60-L86).
[SocketAwaitableEventArgs](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketAwaitableEventArgs.cs#L10-L81)
combines reusable socket event args and an IValueTaskSource, suppresses
execution context flow and handles the completion race. Completion
before registration can queue a continuation to the pool. Counting
one pool hop for every async operation would be wrong.

**WireLab** starts [bounded accept slots](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Server.cs#L87-L111)
behind a launch gate. After [NoDelay and transport selection](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Server.cs#L166-L176),
the Linux path uses a shared edge-triggered epoll watch. A
[batch](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/SocketWatch.cs#L180-L230) collects up to 128 events, checks
slot generations and can run the continuation on the watch thread.
The remaining sides can move to the pool after about 200 µs or when
the moving cost exceeds about 30 µs. A [standby](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/SocketWatch.cs#L235-L270)
can take over if the owner remains away for about 1 ms. The pool-only
interval backs off from 10 to 1,000 ms. These are heuristics, with no
hard latency guarantee. Fast callbacks can save dispatch work. A slow
callback can delay unrelated sockets until handoff. The portable
switch changes the transport, readiness and write strategy together.

### 2. Where the bytes wait

[Kestrel's receive loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L134-L187)
normally [waits with an empty buffer](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketReceiver.cs#L15-L41)
before requesting pipe memory. It receives into that memory, advances
and flushes. A pending flush stops further reads. The
[transport defaults](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketTransportOptions.cs#L33-L96) use 1 MiB
for input and 64 KiB for output, resuming at half the pause threshold
in the factory. These are flow-control settings, not up-front
allocations or an upper bound on per-connection memory. A 64 KiB body
plus headers can meet the output threshold. The samples do not count
actual pauses. The send and receive loops use AggressiveOptimization.

[WireLab](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Wire.cs#L28-L86) rents an 8 KiB input window on demand.
It can keep its leases if the next request is ready and returns them
when the idle readiness wait suspends, after any pipelined suffix is
consumed and output finishes. On the [watched reader](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/SocketWatch.cs#L379-L421)
a full read allows another immediate attempt. A short read normally
waits for a report. The normal GET path advances one exchange at a
time. Awaiting the write limits read-ahead for a slow consumer.
Kestrel can overlap receive, processing and drain through the pipes.
A four-sender loopback workload barely exercises the value of that
decoupling with slow peers.

### 3. Parse, materialize and reuse

* Kestrel walks a SequenceReader. Its [request-line fast path](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L406-L489)
  calls [GetKnownMethod](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/HttpUtilities.cs#L213-L243).
  One 32-bit comparison recognizes GET plus the space. Longer spans
  can use a 64-bit load, index and masked match. [Header scanning](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L586-L638)
  searches the current span first. A [split field](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L207-L241)
  can use 256 bytes on the stack or a pooled array.
* Kestrel [compares the previous raw target](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L409-L459)
  with the new ASCII bytes. A match can reuse path, raw target and
  query. [Generated header code](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpHeaders.Generated.cs#L7877-L7904)
  uses presence bits and compares a single previous known value before
  decoding. [Reset](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L30-L78) tracks the
  previous set. See the upstream [known and custom field test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L2117-L2175)
  and [object reuse test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L1426-L1465).
  This fixed path and identical Host favor those fast paths.
* WireLab [scans the borrowed window](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Wire.cs#L132-L193), reuses
  [literal methods and the root](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Server.cs#L580-L612) and can skip
  decoding unselected fields under [projection](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Server.cs#L275-L299).
  The ordinary store asks for owned strings. It decodes /stored-body
  again and materializes retained values. No rented slice may escape
  into an application that retains a request. An immutable prior
  string is a possible optimization. A cache also keeps bytes alive
  on idle connections. Measure both effects with changing paths.

### 4. Dispatch, serialize and send

[Kestrel's protocol loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L648-L794) runs body
control and the hosting create/process/dispose lifecycle even for a
terminal delegate. That does not imply a new allocation at each step.
[FirstWriteAsync](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1OutputProducer.cs#L495-L513) builds headers
and starts the body together. For this WriteAsync path the
[writer](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1OutputProducer.cs#L569-L603) writes the supplied
span into pipe storage, commits and uses a timed flush. The
[send loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L269-L322) reads the
sequence. [SocketSender](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketSender.cs#L18-L94)
can send a single segment or reuse a list for scatter/gather. That
last optimization avoids a flattening copy after the pipe. It does
not remove the earlier write into the pipe. An app filling memory
obtained from the writer would be a different workload.

WireLab's [response plan](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/Application.cs#L215-L273) can append a
small body to spare space in the [pooled head](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/ResponseBuffer.cs#L18-L40).
With a large stored array the [watched writer](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/SocketWatch.cs#L424-L470)
can issue a two-segment send directly from head and body, advance
partial sends and subscribe for write readiness on WouldBlock. Portable
streams write the two pieces separately. This saves a potential
64 KiB staging copy in user space. The caller still owes stable memory
until completion and the kernel still has work. Both servers support
scatter/gather. The difference is **which memory reaches the socket**.

Kestrel also [publishes formatted Date bytes on heartbeat](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/DateHeaderValueManager.cs#L28-L58)
and [uses them directly](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L1291-L1295).
[Upstream tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L23-L81)
cover reuse and refresh. WireLab [formats UTC into the head](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/ResponseBuffer.cs#L90-L103)
each time. The latter avoids a managed string but spends CPU per
reply. RFC 9110 §6.6.1 freshness, clock changes and concurrency would
need checks before adopting a cache.


## How the older results fit

The long-warmup [scale archive](../csharp-watch.csv) came from
[301951ad](https://github.com/davidfowl/wirelab/tree/301951adaf8baaa33371f0b96c512e89254f813a/bench/scale).
The [Kestrel application](https://github.com/davidfowl/wirelab/blob/301951adaf8baaa33371f0b96c512e89254f813a/comparison/boundary/kestrel/Program.cs#L63-L68)
hashes the entire stored value on each GET, converts the digest to hex,
constructs an EntityTagHeaderValue and passes it to Results.Bytes. The
[WireLab application](https://github.com/davidfowl/wirelab/blob/301951adaf8baaa33371f0b96c512e89254f813a/comparison/boundary/csharp/Program.cs#L67-L74)
checks for a wildcard and returns the array. The ordinary client sends
no condition. This is application work specific to our fixture.
The CSV has no binary hashes. The historical attribution assumes the
checked-in hosts were used.

Medians of seven rounds, WireLab / Kestrel. Four requests in flight
throughout. 200,000 warmup GETs except 20,000 at 1 MiB.

| Case | GET/s | Process CPU µs/GET | p99 µs | Replacement connections |
|---|---:|---:|---:|---:|
| 3 B | 60,771 / 39,135 | 13.0 / 45.2 | 192 / 337 | 400 / 0 |
| 64 KiB | 33,264 / 14,021 | 23.0 / 136.7 | 287 / 846 | 200 / 0 |
| 1 MiB | 4,946 / 1,993 | 268 / 1,266 | 2,155 / 4,620 | 20 / 0 |
| 100 open | 60,788 / 35,167 | 13.8 / 50.4 | 188 / 335 | 399 / 0 |
| 1,000 open | 55,547 / 30,580 | 15.3 / 58.5 | 196 / 342 | 16 / 0 |

Three more useful controls, each from a separate experiment:

1. **Hold the app fixed.** Moving WireLab to SocketWatch in that same
   [series](../#c-after-its-own-socket-watch) moved CPU from 37.7 to
   13.0 µs at 3 B and 55.1 to 23.0 at 64 KiB. In the short window
   3 B CPU instead went from 54.7 to 55.5. Warmup changes the answer.
2. **Remove the hash on both sides.** The [paired benchmark](../../paired/Program.cs)
   used direct route checks and precomputed arrays, server GC, tiering
   disabled and connections closed by the client every 64 requests.
   The [older reader](../../paired/reader/#what-did-we-save-by-parsing-request-heads-as-bytes)
   at 81ef173 used less CPU in all 24 [pairs](../../paired/reader/matched.csv).
   Four lanes delivered 18,620 / 14,970 GET/s at 3 B and
   14,626 / 10,312 at 64 KiB. **Kestrel allocated less on small
   replies** (221 versus 687 managed B/GET), while WireLab allocated
   less at 64 KiB (591 versus 1,287). The 3 B route here also writes
   three extra fields. This establishes a historical advantage without
   the validator. It does not predict current allocation.
3. **Change the concurrency.** The [1,000-client waves](../active/)
   measured 42,860 / 16,158 checked GET/s with the original stores,
   including client barriers. At [10,000 paused connections](../idle/)
   Kestrel held 180.63 MiB PSS versus 265.93 for WireLab. WireLab's
   first-wave p99 was 287 ms versus 1,225 ms, with dispatch p99 alone
   at 260 / 411 ms. Percentiles cannot be subtracted to recover server
   latency. The earlier 1,000-open scale archive also favored Kestrel
   on end PSS. Buffer lease behavior has since changed. Neither
   archive measures today's retained heap.

## Method and limits of the new comparison

* [Harness at 78d3f06b](https://github.com/davidfowl/wirelab/commit/78d3f06b).
  Linux x64 loopback on a shared EPYC 9V74 host, affinity 0–4 and
  cgroup quota of four CPUs. SDK 11.0.101, runtime 11.0.1, Release,
  server GC requested in both runtime configs. Normal tiering. No
  processor count override. Other builds and checks shared this host.
  No external clients, proxy or TLS.
* [Build](build.py) copies the applications into a disposable directory.
  Original → plain removes hashing, formatting, the validator object,
  validator handling and its bytes on the wire together. Plain →
  [terminal](Terminal.cs.in) removes route binding, the result helper
  and Content-Type. It looks up the slash-prefixed path directly.
  Kestrel still writes Server. WireLab still checks control routes
  and If-None-Match. Identical response bodies do not imply identical
  work. Neither synthetic endpoint replaces the comparison application.
* [Capture](run.py) starts a fresh process, stores the pattern and
  checks a GET with Connection: close for length, exact body and the
  expected validator. The [Go 1.27.5 driver](../main.go) checks status,
  declared size, absence of transfer coding and every body byte on
  timed exchanges. It does not verify all headers on each GET.
  WireLab's [100-request limit](https://github.com/davidfowl/wirelab/blob/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8/src/csharp/ServerOptions.cs#L112-L119) means
  more dials. The driver includes redials in throughput and process
  CPU, outside individual request latency. The driver uses four open
  connections, four senders and a closed loop. Slow replies reduce
  offered load. This cannot establish maximum sustainable throughput.
* Each label appears once in each position per size, alternating size
  order. Adjacent pairs are not fully balanced. We have two WireLab
  runs per round and only one of each Kestrel variant. CPU is the
  [whole process clock](../../library.py#L25-L31) per checked GET.
  [Sampling](../copy_path/run.py#L66-L112) spans the go signal to
  receipt of the summary, including client sorting. GET/s uses the
  driver's narrower wall clock. Task counters cover threads present
  and named consistently at both ends. Wait is summed runnable delay,
  can overlap across threads and excludes sleeping. Tier is CPU on
  matched .NET Tiered JIT threads. It misses compilation elsewhere.
  Preserve churn and signed clock residuals. PSS is proportional
  resident memory, excluding kernel sockets. It cannot tell how many
  bytes were allocated per request.
* Independent reviewer shutdown_review rebuilt 78d3f06b and checked
  all 12 variant/size combinations on separate ports. The responses
  had one expected length each and only original had the expected
  ETag. Two watch threads were visible on default and repeat, zero
  elsewhere. Different build paths gave different assembly hashes.
  The reviewer did not repeat timings. Reviewer blood_progress
  separately traced the original store mismatch and historical results.
* [Tests](test_kestrel.py) alter counts, rotation, identity, framing,
  ETag, watch selection and client accounting. A consistent edit to
  wall time still passes. Archives are observations, not signed
  attestations. [Ratio.lean](../targets/Ratio.lean) checks all 54
  paired grades, conditional on the Python grouping and exact median.
  Scheduling and memory ownership are unchanged. No new concurrency
  model is claimed. Existing TLC checks cover bounded schedules, not
  relative speed or the .NET runtime.

## Reproduce

Replay needs the repository Python dependencies and Lean 4. Rebuilding
also needs Go and the pinned .NET SDK. Use a new directory. This host
denied network namespaces, so ports 18121 and 18125 were reserved for
exclusive loopback use. The manual comparison has no CI trigger.

```bash
source env.sh
unset DOTNET_PROCESSOR_COUNT
export UseSharedCompilation=false
m=bench.scale.kestrel
python -B -m "$m.replay"
python -B -m unittest "$m.test_kestrel"
out=$(mktemp -d)
python -B -m "$m.build" "$out/stores"
python -B -m bench.scale.copy_path.build "$out/driver"
python tools/netns.py python -B -m "$m.run" "$out/stores" "$out/driver/client" >"$out/new.jsonl"
python -B -m "$m.replay" "$out/new.jsonl"
```
