# What we’ve learned about HTTP/1.1

**HTTP/1.1 is a distributed state machine disguised as a text protocol.**

Parsing a request is relatively straightforward. The interesting part is getting two programs to agree about what happens next, even when one of them stops reading, the server runs out of workers, or somebody asks the process to shut down.

Here are the seven lessons that changed how we build WireLab.

## 1. There are multiple clocks

A request takes 500 ms. Where did the time go?

```text
Client scheduled
       │  Waiting for the client thread to run
Request sent
       │  Network and kernel buffering
Server sees the request
       │  Waiting for capacity and a worker
Handler runs
       │  Processing and backpressure
Response written
       │  Network and client scheduling
Client observes completion
```

We made the same C# shutdown test fail two ways. First we delayed the server timer by 400 ms. Then we let the server finish on time and paused the observer **after it had already seen the connection close**. The test reported almost identical delays.

We now ask which event a deadline applies to and put a timestamp there. If the promise is about what the client experiences, we keep the client’s clock too. [See the two traces side by side.][clocks]

## 2. Correctness has several dimensions

A server can send every expected response and still leave a client waiting far too long.

| Property | What are we asking? |
| --- | --- |
| Protocol correctness | Did the right request get the right response? |
| Framing | Did we consume exactly the right bytes? |
| Safety | Can two workers think they own the same connection? |
| Liveness | Will an eligible request eventually complete? |
| Timeliness | Will it complete within its budget? |
| Fairness | Can another client keep taking its turn? |
| Recovery | Do resources come back after traffic subsides? |
| Lifecycle | Can we stop and replace the server under traffic? |

Blood gave us a particularly clear example. Eight clients had each sent the first byte of their next request. A ninth client sent a complete GET and waited over a second. Once the server accepted it, a worker picked it up in about a tenth of a millisecond or less.

We could have spent weeks making worker dispatch faster. **The ninth client needed a place to go.** Giving it one spare connection slot brought the wait below 7 ms in those trials, with the same eight workers. [Follow the ninth client.][first]

## 3. HTTP leaves a lot of production behavior unspecified

HTTP tells us to send responses to pipelined requests in order. It also tells a server to consume the entire request body or close the connection after replying. Otherwise, the next request could start in the middle of the previous body.

We still have to make some of the hardest decisions ourselves.

- How long should we wait for a client sending one byte at a time?
- Which idle connection gives up its place when the listener fills up?
- How much memory may slow readers hold between them?
- When shutdown begins, how long should an upload have to finish?

These choices are part of the server’s contract with its users. Two conforming servers can behave very differently under pressure. Before comparing them, write down what each promises to the client already connected **and** to the one waiting outside. [HTTP persistence rules][rfc] · [Our listener policies][policies]

## 4. Keep-alive is considerably more complicated than it looks

Try three requests on one connection.

```text
GET /a  →  body A       GET /b  →  body B       GET /a  →  body A
```

The server has to remember unread bytes that belong to the next request, forget state that belongs to the previous one, and preserve anything the application is still using.

We deliberately broke reuse in two C# builds. Both passed repeated identical GETs. Changing just the target or Host exposed stale replies. In Blood and native Rattle, reversing which slow reader got disconnected left the expected number of survivors in one test. We caught it by checking **who** survived and what their next request returned.

A million identical requests can miss a mistake that the second distinct request exposes. [Changing one field][reuse] · [Following the surviving connections][slow]

## 5. Performance is fundamentally about ownership

Who owns the bytes? How long can they keep them? What must we copy before somebody else can use the buffer?

In C#, a handler that needs one field can ask us to keep just that field. On a 50-field request, that saved 89% of managed allocation. On a short GET, Kestrel still allocated less than every WireLab interface we measured. The useful optimization depends on what the application needs to see and keep.

In native Rattle, we saw every byte of upload credit come back while the process stayed above its memory ceiling. The server was ready to admit another upload. The operating system still counted the pages as resident.

In Blood, letting a worker stay briefly with a client after a large reply helped several workers send concurrently. Together with a change to the store’s lock, that gave us 35% more 64 KiB replies per second while spending 14% more CPU on each one.

In [C17](../../../src/c), an idle connection used to hang on to the buffers for its last request. Now the socket keeps an 80-byte slot. Each worker can keep one spare set of buffers. With 1,000 open connections and four active senders, median process memory at the end of the run fell from 140 MiB to 1.5 MiB, measured as proportional set size. With just four connections, memory went up. Eight workers could keep more buffers than four sockets needed. [Compare the four alternating rounds.][c-slots]

**Throughput, CPU efficiency and memory recovery can move in different directions.** Decide which resource you are trying to save before you call a change faster. [C# allocations][fields] · [Rattle recovery][recovery] · [Blood throughput][large]

## 6. Formal verification has a very specific sweet spot

Each technique has caught something the others could miss.

| Technique | Where it earns its keep |
| --- | --- |
| Lean 4 | Proving an accounting rule or state transition for every input in the model |
| TLA+ and TLC | Exploring which orders of events can lose work or leave both sides waiting |
| Native execution | Finding out what the compiler, runtime and operating system actually do |
| Deliberately broken builds | Discovering which mistakes our tests would let through |
| Sustained load | Seeing what accumulates after the first burst looks fine |
| Production comparisons | Learning where our design is competitive and what another server does better |

Consider `100 Continue`. The client waits for permission to send the body. The server waits for the body before giving permission. Both can wait forever. Send the whole request in one write and you might never notice. That changed how we test all three languages. [See who sends the next byte.][continue-model]

There’s an equally important limit. A fair scheduler can delay a worker for ten seconds and still run it eventually. A proof of eventual progress leaves a one-second deadline wide open.

## 7. Each language is teaching us something different

- **Blood** made us separate the lifetime of a connection from the lifetime of a worker. A slow client can give up its worker and still occupy the last available place.
- **Native Rattle** made us follow memory beyond the last reply. We now watch the quiet periods between bursts as closely as the peak.
- **C# on .NET 11** made us look at what the application retains and when the runtime schedules its next operation. Both can dominate the cost of a tiny response.
- **[C17](../../../src/c)** let us change the worker count without changing the program. With four senders rotating among 1,000 connections, one worker served a median 61,170 three-byte replies per second against 31,177 for one nginx process. With four connections and 64 KiB replies, nginx served 39,561 against 19,113 for the same C worker. These short runs shared four CPUs with other work. [The workload changed the winner.][c-pools]

These are lessons we would take into the next server, whatever language we used.

## Where this is going

One of the most useful things we can build is an **executable specification of how an HTTP server should behave under pressure**. We should be able to take the same question to WireLab, Kestrel, nginx or Go, state the policy each server chose, and see what happens to an individual request.

From the first byte through reuse or shutdown, we want to answer five questions.

1. **Who owns it?**
2. **What resources does it hold?**
3. **What event can advance it?**
4. **When must that event happen?**
5. **What happens if it never does?**

---

WireLab engineering report · 27 December 2026

[Detailed experiments and measurements][detail] · [Research journal](../../JOURNAL.md) · [Current release criteria](../../READINESS.md#production-exit-criteria)

[c-slots]: https://github.com/davidfowl/wirelab/blob/5cda2f44/bench/scale/README.md#what-does-a-quiet-c-socket-retain
[c-pools]: https://github.com/davidfowl/wirelab/blob/5cda2f44/bench/scale/README.md#how-many-workers-help-with-four-senders
[detail]: https://github.com/davidfowl/wirelab/blob/5dd2285d205e32dd1e9bd17636c1f04a07daf55d/docs/reports/2026-12-27/README.md
[rfc]: https://www.rfc-editor.org/rfc/rfc9112#section-9.3
[clocks]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/shutdown/reader_clock/trials.jsonl#L2-L3
[large]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/README.md#blood-after-it-stays-with-a-client
[policies]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/spec/CONNECTIONS.md
[reuse]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/reuse/
[fields]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/fields/
[recovery]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/long_run/
[continue-model]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tla/ContinuePipeline.md
[first]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/admission/handover/window/first_accept/
[slow]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/slow_replies/
