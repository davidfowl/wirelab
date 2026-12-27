# What we’ve learned about HTTP/1.1

**WireLab engineering report · 27 December 2026**

[Evidence snapshot at 2391602a][snapshot] · [Current release decision](../../READINESS.md) · [Previous executive review](../2026-12-26/)

**HTTP/1.1 is a distributed state machine disguised as a text protocol.** A server can parse every byte correctly, send every expected reply and still leave one client waiting too long. Even when we catch a missed deadline, we can blame the wrong process.

The most useful question we’ve learned to ask is **which event did we actually observe?** Here’s what happened when we asked it of our C#, Blood and native Rattle servers.

## 1. Where did the 400 milliseconds go?

A client measures an interval that crosses several queues. Even on loopback, the kernel, the server and the load generator all get a turn.

```mermaid
sequenceDiagram
    participant C as Client
    participant K as Kernel
    participant S as Server
    participant H as Handler
    Note over C: Scheduled start → actual start
    C->>K: Send request
    K->>S: Socket becomes readable
    Note over S: Wait for a worker
    S->>H: Dispatch request
    H-->>S: Produce reply
    S-->>K: Write bytes as space permits
    K-->>C: Read reply
    Note over C: Validate and record completion
```

Consider a real C# shutdown test. A reader had a 2,400 ms body budget. The test allowed another 300 ms beyond the latest estimated deadline for the observer to finish its checks. One run finished **422.1 ms late** relative to that deadline. Where had the time gone?

We deliberately delayed the observer in one experiment and the server timer in another. Here are two [recorded trials][clocks], in milliseconds relative to the latest estimated deadline. Negative means early.

| Event | Observer held | Server timer held |
| --- | ---: | ---: |
| Runtime timer callback invoked | −22.1 | +411.3 |
| Application caught cancellation | +2.8 | +428.9 |
| Client finished checking end of stream | +32.0 | +439.6 |
| Observer returned to the deadline check | **+432.3** | **+439.6** |

In the first column the client had already seen the connection end at +32 ms. We then paused the observer for 400 ms. In the second, the server itself delivered the timer late.

**The original test failed all 18 controls with the same diagnostic.** Recording the intermediate events distinguished all nine observer delays from all nine server delays. The original incident lacks those timestamps, so its cause remains open. A separate reader also missed its shutdown grace window in one of nine unaltered instrumented runs.

[Clock definitions, implementation and limits][clock-study] · [Replay the classifier][clock-replay]

## 2. What does a passing test promise?

| Property | Question for a particular request |
| --- | --- |
| Protocol semantics | Did the right request get the right response? |
| Framing | Did we consume exactly this message and preserve the next one? |
| Safety | Can two workers believe they own the same connection? |
| Liveness | Will an eligible request eventually make progress? |
| Timeliness | Will it finish within its budget? |
| Fairness | Can other clients repeatedly take its turn? |
| Recovery | What memory, sockets and workers remain after traffic subsides? |
| Lifecycle | What happens to work already in flight when the listener stops? |

In a [native Blood experiment][dispatch], **984 arrivals across 60 bursts** received a complete reply within one second of the connection attempt. Each of three configurations served 328 arrivals. Every surviving connection answered a follow-up GET.

Two other trials on the experimental direct dispatcher left eight clients active with partially sent requests. The new clients waited **1,225.674 ms** and **1,145.063 ms**. Both tests passed. They required progress while existing clients were active. The one-second deadline applied to replacing quiet connections in the first experiment.

At 512 places and 65 arrivals, direct dispatch reduced median server CPU from 107.36 to 95.03 µs per arrival. Yet the slowest reply took longer in **all four** paired comparisons. Median client CPU for the whole trial, including setup and follow-ups, rose from 428 to 494 ms. Those measurements alone cannot tell us where the extra wait occurred.

We kept the existing dispatch policy. The timings predate the [large-reply change][large]. They describe the builds in the experiment.

## 3. Which rules come from HTTP?

[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires a server to consume the entire request body or close the connection after its response. Otherwise, bytes left over from the body could be read as the next request. [Section 9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) requires responses to pipelined requests to be sent in request order.

That ordering guarantee applies **within a connection**. It says nothing about how long another connection should wait for a worker.

We have to choose [listener policies][policies] for slow uploads, idle eviction, admission under load and shutdown grace. Each policy needs a start event, an end event, a budget and a description of what the other clients are doing. “Serve the next client within a second” gives a budget. We still need the two events and the workload.

## 4. Keep-alive makes the next request part of the test

Try three requests on the same connection. Give each target a different response body.

```text
GET /a  →  body A       GET /b  →  body B       GET /a  →  body A
└────────────────── one TCP connection ─────────────────┘
```

A server must preserve unread bytes belonging to the next request while retiring the previous request’s state. An application may still hold a reference to an earlier request. Reusing storage too soon can change what that application sees.

In [two deliberately altered C# builds][reuse], we reused a previous string based on length. One did it for the target, the other for Host. Identical requests passed. Varying just the affected input produced **32 stale replies out of 64** on each faulty build.

We saw the same trap in a [header experiment][fields]. [Field names compare without regard to case](https://www.rfc-editor.org/rfc/rfc9110#section-5.1). For the field used by our handler, the order of repeated values matters. The timed requests either omitted both candidate fields or gave them the same value.

| Deliberate handler mistake | Ordinary timing inputs | Wrong replies in 64 two-occurrence probes |
| --- | --- | ---: |
| Read the adjacent field | Passed | 36 |
| Read only the first occurrence | Passed | 32 |

All five unaltered paths agreed with the [Lean selection model][selection] on 80 probes. Even that check has a limit. In 56 of the 64 two-occurrence probes, different inputs can produce the same fallback body. To test whether a handler can safely keep an earlier request, we also inspect the retained fields after later requests finish.

**Change one thing that the next reply must reveal.** A million identical GETs can miss a mistake that the second distinct GET exposes.

## 5. How much does it cost to keep a request?

We measured a handler that needs one custom field. Here is the median managed allocation per GET in [100 fresh .NET processes][field-runs] serving 409,600 measured requests. Each response had a three-byte body.

| Handler interface | Short request | 50 fields |
| --- | ---: | ---: |
| WireLab C# · full request | 550 B | 5,257 B |
| WireLab C# · keep selected fields | 497 B | 574 B |
| WireLab C# · buffered endpoint | 503 B | 571 B |
| WireLab C# · borrow during the callback | 415 B | **483 B** |
| Kestrel · terminal delegate | **179 B** | 4,170 B |

Selecting one name cut managed allocation by **89%** on the wide request. The parser still checked every field. The asynchronous handler could keep its selected values. A synchronous handler borrowing a view had to copy anything it wanted to keep.

Kestrel made the whole header collection accessible. It allocated fewer managed bytes per short GET than every WireLab path here. Its [source][kestrel] shows specialized handling for known headers, reusable request state and pooled transport resources. Our wide fixture used custom names. The source review and the installed ASP.NET Core 11.0.1 binary have different revisions, so these numbers cannot identify the cost of a particular Kestrel instruction.

No comparison met the CPU improvement rule in all five rounds. Four senders shared two CPUs with the server during concurrent builds. In a [separate stored-response comparison][dated], WireLab led on throughput in all six 64 KiB rounds and three of six short rounds. Neither study establishes a general speed ranking or sustained capacity.

## 6. What can we prove about a deadline?

The [Blood watcher][watch-code] hands connections between workers. While one worker is busy, new bytes can arrive. Some part of the system must remember that work until someone reads it.

| Evidence | What it can establish | What remains outside it |
| --- | --- | --- |
| [Lean 4 field selection][selection] | Scanning in order gives the same accumulator as selecting the matching fields first | Correct classification and trimming of actual wire bytes |
| [TLA+ and TLC][watch] | Ownership and progress across the modeled handoffs under stated fairness assumptions | How many real milliseconds a runnable worker waits |
| [Native controls][dispatch] | Which requests finished, when clients observed them and which connections could be reused | Every ordering the scheduler might choose |
| [Recovery samples][recovery] | What the process retained at each observation | Short peaks between samples and the cause of each retained page |

The [TLC run][watch-run] used two connections, two workers and up to two sends per connection. With at most one blocked worker, TLC visited **58,704 distinct states**. With both workers allowed to block, it visited **60,036**. In the second configuration the model still requires the watcher to notice a stop. It drops the obligation to serve unread data. All six deliberately altered models produced the expected counterexamples.

A fair scheduler can delay a runnable worker for ten seconds and still run it eventually. To claim a one-second deadline we need a bound on that delay or a measurement under an explicit operating envelope. The model also omits failing system calls. The [large-reply test][descriptors] counts open descriptors on real processes.

## 7. What comes back after the burst?

Native Rattle returned all **32 MiB** of upload credit at the end of each of **96 periods**. All **10,368 counted responses** succeeded. Three of eight processes still exceeded their peak memory allowance. All eight missed at least one memory target.

![Quiet resident memory over twelve periods for eight native Rattle processes][quiet]

In one process, quiet resident memory held at 64,804 KiB for two readings. It grew another 3,328 KiB on the last reading and crossed the ceiling. The application could accept more uploads while the operating system still counted those pages as resident.

The [recorded counters][recovery] cannot distinguish live objects, worker stacks and pages retained by the allocator. They do establish why we measure both admission credit and physical recovery. A later [worker activation experiment][activation] preserved availability for 64 handlers, yet both builds missed the quiet growth target in three of six starts.

## Five questions for the next change

C# taught us to track how long an application owns data. Blood taught us to follow a request as it changes workers. Rattle taught us to measure the process after the last reply.

For any request, from the first byte through reuse or shutdown, we should be able to answer five questions.

1. **Who owns it?**
2. **What resources does it hold?**
3. **What event can advance it?**
4. **When must that event happen?**
5. **What happens if it never does?**

Those questions give us a way to compare very different HTTP servers. Start with the same observable promise, check it on a real connection, then deliberately break it and see whether the test notices.

This report collects experiments on several revisions. The [release checklist](../../READINESS.md#production-exit-criteria) tracks the remaining work for each server, including independent verification and security review.

[snapshot]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5
[clocks]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/tests/server/shutdown/reader_clock/trials.jsonl#L2-L3
[clock-study]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/tests/server/shutdown/reader_clock/
[clock-replay]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/tests/server/shutdown/reader_clock/replay.py
[dispatch]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/dispatch/
[large]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/README.md#blood-after-it-stays-with-a-client
[policies]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/spec/CONNECTIONS.md
[reuse]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/reuse/
[fields]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/fields/
[selection]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/fields/Fields.lean
[field-runs]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/fields/trials.jsonl
[kestrel]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/README.md#what-happens-to-one-get
[dated]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/bench/scale/kestrel/dated/
[watch-code]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/src/blood/room.blood
[watch]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/tla/Watch.tla
[watch-run]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/tla/check-watch.py
[descriptors]: https://github.com/davidfowl/wirelab/blob/2391602a562431658a045c2cf0f48159edd5c1b5/tests/library/large_replies.py
[recovery]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/bench/soak/rattle/worker_recovery/long_run/
[quiet]: https://raw.githubusercontent.com/davidfowl/wirelab/2391602a562431658a045c2cf0f48159edd5c1b5/bench/soak/rattle/worker_recovery/long_run/quiet.svg
[activation]: https://github.com/davidfowl/wirelab/tree/2391602a562431658a045c2cf0f48159edd5c1b5/bench/soak/rattle/worker_recovery/activation/
