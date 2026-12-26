[Specification](README.md) / [Connection lifetime](CONNECTIONS.md)

# Which request survives when the listener fills up?

Two clients hold the last two slots. One already has a reply and is waiting to send another request. The other has received 100 Continue and sent one byte of a two-byte upload. A third client wants to make a GET. Closing either connection frees a slot. Only one choice preserves the upload.

```mermaid
sequenceDiagram
    participant A as Idle client
    participant S as Listener
    participant B as Upload client
    participant C as Waiting client
    A->>S: GET /warm
    S-->>A: 200
    B->>S: POST /post, length 2, Expect
    S-->>B: 100 Continue
    B->>S: a
    Note over A,S: A full interval passes with no waiter. Keep A.
    C->>S: Queue GET /other
    S-->>A: Retire at the next poll
    S-->>C: 200, close
    Note over S,B: Graceful shutdown starts with one byte missing
    alt Last byte arrives one tick before expiry
        B->>S: b and a queued GET
        S-->>B: 200 for POST, close without another GET
    else Shutdown deadline expires
        S-->>B: Close without dispatching the POST
    end
```

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) allows idle close. Which peer to retire, the polling interval and the [shutdown deadline](SHUTDOWN.md) are local decisions. The [listener test](../tests/server/simulation/ListenerSchedules.cs) varies capacity from two through five, arrival times, partial heads, initial accept failure, listener ownership and the outcome of the upload. It checks who receives a reply, how often each socket closes, who owns the backlog and when both reserved bytes return.

[Go's idle connection test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L8372-L8436) uses a simulated listener and clock to cross the [buffer release timer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2300-L2325). We read that test and used the same distinction between a timer firing and a reason to close. Our first poll has no waiting client. The next does.

## How does the test control the server?

The [manual clock](../tests/library/csharp/ManualClock.cs) can advance time with timers held or deliver them at their due times. The [scripted transport](../tests/library/csharp/ScriptedStream.cs) accepts bytes in fragments and can block a write. A flush increments a counter synchronously. The inherited Stream.FlushAsync queued work on the system thread pool, which made the next callback depend on real time. The [scheduler](../tests/library/csharp/ScheduleContext.cs) chooses among ready continuations using a seed. Inline continuations still run inline.

The exchange tests call the ordinary .NET 11 library through ServeConnectionAsync. The [listener build](../tests/server/simulation/listener.py) copies the sources and adds type aliases for Socket, NetworkStream and TcpListener where needed. It passes the accepting slot index to the [scripted transport adapter](../tests/server/simulation/ListenerTransport.cs). The polling logic, parser, reservations and graceful stop run from the same source. This test executable differs from the shipped assembly.

After [the startup gate](SHUTDOWN.md#who-owns-a-queued-get-if-c-startup-fails) opens, any registered worker may accept the first peer. The old fixture assumed that peer occupied slot zero. With equal idle timestamps the selection rule breaks ties by slot index. The delayed batch and readable sweep schedules now check that each slot has exactly one peer and apply the same expectations in slot order. The scheduler still chooses the order of accepts.

| Path | Rule checked throughout the schedule | Change that must fail |
|---|---|---|
| [Listener](../tests/server/simulation/ListenerSchedules.cs) | Capacity, retirement only under pressure, one owner per peer, shutdown at equality | Remove a slot, skip idle registration, ignore the waiting queue or add one millisecond to shutdown |
| [Readable input](CONNECTIONS.md#what-if-a-byte-is-waiting-in-the-socket) | Preserve a queued byte before completion of a pending read. Admit a waiting client on a second idle slot when possible. | Remove the availability check or charge a skipped peer against the retirement budget |
| [100 and 103](../tests/library/csharp/InterimScheduleChecks.cs) | The grant precedes upload progress and costs one slot. Each hint flushes before its callback. | Omit the grant or give its slot back |
| [Pipeline](PIPELINING.md) | Two requests can arrive in one read. The successor waits for the first final reply. | Stop after an upload that received 100 |
| [Duplex](../tests/library/csharp/DuplexScheduleChecks.cs) | An incomplete upload or expired clock cannot authorize the final zero chunk or reuse. | Allow the producer to return with unread input |
| [CONNECT and Upgrade](../tests/library/csharp/SwitchScheduleChecks.cs) | One owner after flush, exact switching head and byte-for-byte delivery of read-ahead | Signal close on the tunnel, change the selected protocol or discard buffered bytes |

## What ran?

On .NET SDK 11.0.101 the 1,000 listener schedules accepted 4,503 peers. There were 256 accept retries, 1,000 idle retirements (491 after a reply), 500 borrowed listeners, 500 clean drains and 500 shutdown timeouts. The [earlier run](https://github.com/davidfowl/wirelab/blob/cc5cbd1/spec/SIMULATION.md#what-ran) recorded 503 retirements after a reply. Releasing all workers together adds scheduling choices that consume values from the seeded generator before it chooses whether to send a warmup request.

Two additional fixed schedules queue the first byte separately from completing a receive. They run once per invocation, outside the seed totals. The first uses one slot. The second puts a genuinely idle peer behind the readable one. The [listener controls](../tests/server/simulation/listener.py) caught all 15 altered builds at the expected assertions. The control that inserted a scheduling point without changing release order passed.

Two runs of 5,000 seeds per exchange family gave identical counts. There were 2,497 Continue grants, 4,575 hint callbacks and 2,503 single-write pipelines. Among 1,000 successful duplex exchanges the pending read finished first 664 times and the pending write 336 times. The remaining 4,000 ended through EOF, unread input or one of two deadlines. CONNECT and Upgrade each completed 625 echoes, 417 with buffered input, plus 625 cancellations, 625 timeouts and 625 owner failures.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll exchange-schedule 5000
python tests/server/simulation/listener.py --count 1000 --controls
python evidence/check-simulation.py --exchanges-only
```

Seeds start at zero. To replay a failure at seed 9, run the corresponding command with count 10. Use the same SDK and revision. Output includes path counts to catch runs which never reach a rule. The listener controls use 100 seeds per change and the exchange controls use 500.

These are sampled executions. The scripts cover specific input fragments, clocks and continuation orders. They cannot establish thread safety, fairness, kernel queue behavior, packet delivery or real elapsed time. The real [TCP pressure checks](../tests/library/idle_slots.py) and [shutdown tests](SHUTDOWN.md) remain necessary. No equivalent seeded listener harness ran for Blood or native Rattle in this experiment.
