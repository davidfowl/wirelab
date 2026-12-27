# What we’ve learned about HTTP/1.1

**WireLab engineering report · 27 December 2026**

[Current release decision](../../READINESS.md) · [First edition](https://github.com/davidfowl/wirelab/blob/0f21f89096cfadaaaa2f09a87f095906671a5e58/docs/reports/2026-12-27/README.md) · [Previous executive review](../2026-12-26/)

**HTTP/1.1 is a distributed state machine disguised as a text protocol.** A server can parse every byte correctly and send every expected reply while a client waits too long or the process holds on to too much memory.

Three experiments changed how we think about a passing test.

| Server | What we saw | What we had to measure next |
| --- | --- | --- |
| [Blood](#blood) | A complete GET waited over a second. | When did a place become available, and when did a worker take it? |
| [Native Rattle](#rattle) | All 32 MiB of upload credit came back. | How much memory was still resident between bursts? |
| [.NET 11 C#](#csharp) | Two shutdown checks ran roughly 400 ms late. | When did the timer fire, the application react and the observer finish? |

## Who sends the next byte?

Start with a case all three servers share. A client sends the head of a POST and waits for permission to upload. The server agrees to accept it. The next GET will use the same connection.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as HTTP/1.1 server
    C->>S: POST /echo with Expect 100-continue
    Note over C,S: The client holds the body here
    S-->>C: 100 Continue and the terminating blank line
    C->>S: Three body bytes followed by GET /health
    S-->>C: 200 with the exact echo
    S-->>C: Health response for this application
    S-->>C: End of stream
```

Send everything at once and a server that waits for content before sending the 100 can pass. Hold the body back and the two sides wait for each other. We also tried the opposite mistake. A client that sent the body as soon as it saw the status line could still receive every expected response in order. Only a check on **when it sent** exposed the error in the model.

[All six programs][journal] passed [48 schedules each][continue] across Blood, native Rattle and C#. In 23 of the 48 schedules per program, the client withheld the body until the complete 100 arrived. We tested two applications per language, fixed and chunked bodies, and splits at each encoded body boundary. The echo was identical. The following GET had to return the answer for the right application. A second reviewer repeated all 288 exchanges with the same binaries.

[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) allows a client to stop waiting. Our test client deliberately waits for the whole interim response. [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires the server to consume the entire request body or close after replying. [Section 9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) requires ordered responses to pipelined requests. None of those rules bounds how long **another connection** can wait.

<a id="blood"></a>

## Blood · Where did the ninth client wait?

Eight clients each sent the first byte of their next GET, then paused. Each still had a request in progress. A ninth client sent a complete GET. Could faster worker dispatch get it served within a second?

We [timed both sides of acceptance][first] and the worker’s first visit. We kept eight workers and changed the number of connection places in a separate control. Times are milliseconds. Each row follows one traced request from connection attempt to verified receipt.

| Run | Places | Through acceptance | Accept to worker | Worker to client receipt | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 8 | 1,239.986 | 0.026 | 8.334 | **1,248.346** |
| Reverse | 8 | 1,039.218 | 0.101 | 0.180 | **1,039.499** |
| First | 9 | 0.196 | 0.107 | 0.155 | **0.458** |
| Reverse | 9 | 0.424 | 0.083 | 0.452 | **0.959** |

**All eight places were still occupied at the deadline.** In all four eight-place trials, including the two uninstrumented runs, a full second passed before any of the eight clients began sending the rest of its final GET. Once the server accepted the ninth client, a worker arrived in about a tenth of a millisecond or less in both traces. One extra place brought all four waits below 7 ms.

This is a capacity bound for this workload. Another partial request could consume the spare too. The eight-place test requires progress while all existing clients are active. A separate one-second target applies to replacing quiet connections. We kept both tests and the default 512 places.

### What happened to the requests that got no answer?

In a [separate workload][first] with 2,048 replies per run, three of four runs failed. Six sends on reused connections went unanswered. Another six clients saw EOF before trying to send. For the four unanswered sends with server timestamps, the listener had already accepted another client in the same place before the original client woke up. The old clients woke **214–704 ms** after their scheduled time. We cannot date the exact closures or assign a cause to the other two losses.

Both builds passed a quieter retry with maximum first-reply times under 359 ms. Those earlier failures remain in replay. A benchmark that records only successful request latency would omit the six unanswered sends entirely.

### Can an optimization disappear while every reply still passes?

A Blood worker can wait up to 5 ms for the next request after a response of at least 32 KiB, provided the listener has capacity and at least two other workers are free. Moving the threshold from 32,768 to 32,769 bytes in a [diagnostic build][threshold] still produced all 2,092 expected replies. At exactly 32,768 bytes, the original worker polled locally and saved a partial request after **92 of 160** replies. The altered worker did so **zero** times. Testing just five bytes and 64 KiB would have missed the change.

There is a measurable tradeoff. In [15 separate rounds][large], staying with the client briefly and moving a store copy outside its lock raised 64 KiB throughput from 35,062 to 47,341 requests/s. Server CPU rose from 22.8 to 25.9 µs per reply. Those measurements include both changes. We cannot attribute the gain solely to scheduling.

<a id="rattle"></a>

## Native Rattle · Did the memory really come back?

The application asks whether it can admit another upload. The operating system reports how many pages are resident. Those answers can move in opposite directions.

Native Rattle returned all **32 MiB** of upload credit after each of **96 periods** in an [earlier recovery run][recovery]. All **10,368 counted responses** succeeded. Three of eight processes still exceeded the peak memory allowance. All eight missed at least one memory target.

![Quiet resident memory over twelve periods for eight native Rattle processes][quiet]

In one process, quiet resident memory held at 64,804 KiB for two readings. It grew another 3,328 KiB on the last reading and crossed the ceiling. The counters cannot distinguish live objects, worker stacks and pages retained by the allocator. This observation alone cannot establish a leak.

### Can a worker give memory back without leaving clients waiting?

We tried two changes on [disposable native builds][shared]. First, grow upload storage in stages as bytes arrive. Second, let a worker return unused pages after 500 ms of inactivity only if another worker is still counted as available. One worker alone skips that cleanup. All three builds kept 64 workers.

Here are the mixed-traffic results in KiB. We reversed launch order in the second series using the same executables. Each fresh process ran two five-second periods.

| Build | First peak | Reverse peak | First quiet readings | Reverse quiet readings |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | 90,256 | 96,392 | 73,780 → 90,256 | 80,476 → 96,392 |
| Staged uploads | 46,528 | 55,268 | 40,032 → 46,528 | 52,604 → 55,268 |
| Staged uploads and guarded release | 54,444 | 54,620 | **7,068 → 12,216** | **4,340 → 14,792** |

The combined build used less quiet memory than either alternative at all 22 matched readings. It also cost more CPU per reply on paused uploads in both runs. It brought both mixed peaks under the startup-plus-64-MiB allowance. Every steady client completed at least 104 requests per mixed period across all builds. The slowest small GET took 845 ms against a two-second limit. Server CPU per reply and small-GET p99 changed direction between runs. The longest sampling gap was 653 ms, so short peaks could escape observation.

**The combined build still missed the 10% quiet growth limit in four of eight starts** across fixed, tiny, paused and mixed uploads. A lower first reading makes the same percentage harder to hold. We kept the original threshold.

### Why inspect the middle sample?

One fixed-upload run went from **2,608 → 2,880 → 4,908 KiB**. The last reading included an extra 2,048 KiB of anonymous huge pages. Suppose we could remove that entire increase without changing anything else.

| Quiet reading | Measured KiB | Hypothetical KiB | Maximum allowed KiB |
| --- | ---: | ---: | ---: |
| First | 2,608 | 2,608 | Baseline |
| Middle | 2,880 | **2,880** | 2,868 |
| Last | 4,908 | 2,860 | 2,868 |

The last reading would pass. **The middle reading would still need a 12 KiB reduction.** [Lean checked the arithmetic][gap] against all 42 later samples. This is a conditional bound. We deducted nothing from the real measurements, and the candidate remains experimental.

<a id="csharp"></a>

## .NET 11 C# · Where did the 400 milliseconds go?

Consider a real C# shutdown test. A reader had a 2,400 ms body budget. The test allowed another 300 ms beyond the latest estimated deadline for the observer to finish its checks. One run finished **422.1 ms late** relative to that deadline. Where had the time gone?

We deliberately delayed the observer in one experiment and the server timer in another. Here are two [recorded trials][clocks], in milliseconds relative to the latest estimated deadline. Negative means early.

| Event | Observer held | Server timer held |
| --- | ---: | ---: |
| Runtime timer callback invoked | −22.1 | +411.3 |
| Application caught cancellation | +2.8 | +428.9 |
| Client finished checking end of stream | +32.0 | +439.6 |
| Observer returned to the deadline check | **+432.3** | **+439.6** |

In the first column the client had already seen the connection end at +32 ms. We then paused the observer for 400 ms. In the second, the server itself delivered the timer late.

**The original test reported the same kind of failure in all 18 controls.** Recording the intermediate events distinguished all nine observer delays from all nine server delays. The original incident lacks those timestamps, so its cause remains open. A separate reader also missed its shutdown grace window in one of nine unaltered instrumented runs.

[Clock definitions, implementation and limits][clock-study] · [Replay the classifier][clock-replay]

### Which data can the next request reuse?

An application can retain a request beyond the callback that received it. The server needs to preserve unread bytes for the next request while keeping the previous request’s data intact.

In [two deliberately altered builds][reuse], we reused a string based on length alone. One did it for the target, the other for Host. Identical requests passed. Varying just the affected input produced **32 stale replies out of 64** on each faulty build.

A [field selection experiment][fields] made the reply depend on one custom field. A handler that read the neighboring field and another that took only the first occurrence both passed the timing inputs. When we varied two occurrences around an unrelated field, they produced 36 and 32 wrong replies respectively in 64 probes. The [Lean model][selection] shows that selecting the matching fields in order preserves the handler’s result, assuming correct classification and trimming. We separately checked retained values after later requests finished.

### How much does ownership cost?

Here is the median managed allocation per GET in [100 fresh .NET processes][field-runs] serving 409,600 measured requests. Each response had a three-byte body.

| Handler interface | Short request | 50 fields |
| --- | ---: | ---: |
| WireLab C# · full request | 550 B | 5,257 B |
| WireLab C# · keep selected fields | 497 B | 574 B |
| WireLab C# · buffered endpoint | 503 B | 571 B |
| WireLab C# · borrow during the callback | 415 B | **483 B** |
| Kestrel · terminal delegate | **179 B** | 4,170 B |

Selecting one field saved **89%** on the wide request while still validating every line. An asynchronous handler could keep the selected fields. A synchronous handler borrowing a view had to copy anything it wanted to keep.

[Kestrel][kestrel] exposed the whole header collection and allocated fewer managed bytes on the short request than any WireLab path here. The wide fixture used custom names. None of these CPU comparisons cleared the improvement threshold in all five rounds on two shared CPUs. In a [separate stored-response test][dated], WireLab led on throughput in all six 64 KiB rounds and three of six short rounds. The result depends on what the handler does and how long it owns the data.

## Blood and Rattle · Which connection should close?

A slow reader can leave the server holding an unfinished response. Both native stores charge the full encoded reply, including its headers, against a [128 MiB local budget][slow]. When the next reply would exceed that budget, the oldest waiting replies must make room. HTTP framing matters here. After cutting a fixed-length response short, a server cannot send the next pipelined reply on that connection. The client could read it as the missing body bytes.

We forced large responses to wait and checked each surviving connection’s **next** reply too. One worker made the admission order observable.

| Pending work | Blood closed | Native Rattle closed | What an easier test would miss |
| --- | --- | --- | --- |
| 21 replies totaling exactly 128 MiB | None | None | Rejecting equality |
| The same replies plus one body byte | Client 1 | Client 1 | Ignoring the response heads |
| 22 replies with 6 MiB bodies | Client 1 | Client 1 | Reversing the selection rule closed client 21 in both altered builds |
| Three 4 MiB bodies and twenty 6 MiB bodies | Clients 1 and 2 | Clients 1 and 2 | After one removal the bodies fit exactly, but the heads still cost bytes |

For **each** server, 294 of 306 large replies finished across the two runs. The 12 interruptions were the expected ones. The slowest small GET took 227 ms on Blood and 480 ms on Rattle. We verified the interruption order with one worker. The separate multiworker admission question remains open.

This is why counting successful responses is insufficient. Two servers can finish the same number of replies and interrupt different clients.

## What can a proof tell us about a deadline?

| Check | What it establishes | Where the evidence ends |
| --- | --- | --- |
| [Continue exchange][continue-model] | Under reliable ordered delivery and fair progress, the modeled peers finish. Making the server wait for the body exposed a deadlock. | A real timeout alone cannot identify which peer waited. |
| [Blood watcher][watch] | TLC explored 58,704 states with at most one blocked worker and 60,036 with both allowed to block. The latter still requires notice of shutdown. | The second configuration drops the service guarantee. Neither configuration bounds milliseconds. |
| [Native Rattle worker guard][guard] | A worker can defer cleanup to leave capacity for another arrival. A controlled schedule exposed both workers cleaning up at once without the guard. | Available workers still need CPU time. Releasing pages can raise later allocation costs. |
| [Shared reply budget][slow] | Lean checks the shortest prefix of charges to remove. TLC caught reversed selection, a missing refund and a premature successor. | The model serializes offers. Socket observations identify the actual interrupted clients. |
| [C# deadline observer][clock-study] | Two causal histories produce the same late observation. Intermediate timestamps separate the controls. | We cannot reconstruct missing timestamps from an earlier failure. |

A fair scheduler can delay a runnable worker for ten seconds and still run it eventually. A one-second promise needs a start event, an end event, a budget and a description of the competing work. Each [listener policy][policies] should make those choices explicit.

## What does a passing test promise?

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

## Five questions for the next change

Blood taught us to distinguish waiting for a place from waiting for a worker. Rattle taught us to measure the process after the last reply. C# taught us to time the observer as well as the server.

For any request, from the first byte through reuse or shutdown, we should be able to answer five questions.

1. **Who owns it?**
2. **What resources does it hold?**
3. **What event can advance it?**
4. **When must that event happen?**
5. **What happens if it never does?**

Those questions give us a way to compare very different HTTP servers. Start with the same observable promise, check it on a real connection, then deliberately break it and see whether the test notices.

This report collects experiments on several revisions. [The evidence snapshot](https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d) includes the sources, controls and archived measurements. The [release checklist](../../READINESS.md#production-exit-criteria) tracks the remaining work for each server, including independent verification and security review.

[clocks]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/shutdown/reader_clock/trials.jsonl#L2-L3
[clock-study]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/shutdown/reader_clock/
[clock-replay]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/shutdown/reader_clock/replay.py
[large]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/README.md#blood-after-it-stays-with-a-client
[policies]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/spec/CONNECTIONS.md
[reuse]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/reuse/
[fields]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/fields/
[selection]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/fields/Fields.lean
[field-runs]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/fields/trials.jsonl
[kestrel]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/README.md#what-happens-to-one-get
[dated]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/scale/kestrel/dated/
[watch]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tla/Watch.tla
[recovery]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/long_run/
[quiet]: https://raw.githubusercontent.com/davidfowl/wirelab/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/long_run/quiet.svg
[journal]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/docs/JOURNAL.md#L6130-L6150
[continue]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/conformance/README.md#can-the-client-wait-for-100-continue
[continue-model]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tla/ContinuePipeline.md
[first]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/admission/handover/window/first_accept/
[threshold]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/partial_heads/after_reply/
[shared]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/shared_idle/
[gap]: https://github.com/davidfowl/wirelab/blob/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/shared_idle/Gap.lean
[slow]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/tests/server/slow_replies/
[guard]: https://github.com/davidfowl/wirelab/tree/9ed8a2bfc7c7b41ccf9ea2bd40a71598824bfb7d/bench/soak/rattle/worker_recovery/keep_one/
