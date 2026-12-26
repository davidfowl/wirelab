# How long does a healthy stream last?

Build the [three applications](../../examples/live). From the repository root on Linux, run

```sh
python -m bench.live --fill csharp blood rattle
```

The driver launches a fresh loopback process for each run. The mixed run holds four event subscriptions, leaves one reader behind, interrupts a fifth subscription and keeps a raw echo connection open without consuming more output. A poller waits while a publisher on another socket sends binary data. A second poll must time out. For duplex the client withholds the next chunk until the entire previous piece comes back. A buffered echo cannot pass. Native Rattle reports duplex unsupported pending [#83](https://github.com/davidfowl/wirelab/issues/83).

The Upgrade client first checks raw bytes sent with the HTTP head and again after receiving 101. Then it stops reading, sends up to 16 MiB and records the first 100 ms wait for socket writability. The reported bytes include kernel buffers. A send wait alone cannot distinguish server backpressure from an unscheduled client or worker. The client disconnects before shutdown.

The driver checks every expected event, requests a graceful stop with the streams open and requires the last chunk from every remaining subscription. It checks the process reports `Drained` separately. With `--fill` a second run holds one event stream per slot. To increase the load, pass for example `--slots 32 --streams 28 --events 10`. Reserve four slots for independent traffic in the mixed run.

## What did one run show?

At [ef8d58e](https://github.com/davidfowl/wirelab/commit/ef8d58e) each of 36 subscriptions received four consecutive events and the final chunk. All three stalled writers produced an observed send wait. Each full trial used eight slots. The table reports process CPU during the active interval in milliseconds and process high-water RSS before stop in KiB. Startup and stop CPU are outside this interval. RSS includes startup.

| Host | Mixed CPU | Mixed RSS | Full CPU | Full RSS | Mixed / full stop, ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| .NET 11 | 1044.73 | 42380 | 1124.80 | 36400 | 203 / 284 |
| Blood | 68.09 | 2520 | 16.39 | 2496 | 162 / 192 |
| Native Rattle | 50.91 | 1400 | 54.76 | 1388 | 172 / 147 |

These are single observations under concurrent compiler load. The C# process includes JIT work and Rattle skips duplex. They cannot rank the hosts, bound memory growth or establish maximum sustainable concurrency. A second checkout repeated all six trials using the same executables. The driver bounds client waits but cannot time admission, prove the poll was already in its handler when POST ran, or infer the exact grace cutoff from process exit.

## The failing case

```sh
python -m bench.live.deadline --seconds 1 csharp blood rattle
python -m bench.live.deadline csharp blood rattle
```

The second command gives each application 33 seconds to keep emitting events 100 ms apart. It exits nonzero for a premature end. The JSON lines retain every event time relative to the response head. On a repeat run of [ef8d58e](https://github.com/davidfowl/wirelab/commit/ef8d58e) each client saw EOF at a chunk boundary without the required last chunk.

| Host | Events | EOF, ms | Next poll returned 204, ms | Drain, ms |
| --- | ---: | ---: | ---: | ---: |
| .NET 11 | 278 | 30055.70 | 503.44 | 138.69 |
| Blood | 282 | 30103.07 | 566.21 | 152.90 |
| Native Rattle | 289 | 30052.13 | 505.49 | 4.17 |

Each listener remained useful and later drained. Each earlier stream was incomplete under [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8). The reader had been keeping up. Sending another event did not renew the total write budget. [#127](https://github.com/davidfowl/wirelab/issues/127) tracks the service policy for longer responses. Keep this failed run visible when comparing any change.

## Longer subscriptions

Use the [response lifetime policy](../../spec/LIVE-RESPONSES.md) and the same three executables as the failing control. The new Linux driver runs three fresh processes per host.

```sh
python -m bench.live.lifetime --quick csharp blood rattle
python -m bench.live.lifetime csharp blood rattle
```

1. **Expiry.** Give a stalled reader the only slot, a 3,000 ms budget and a 5 ms event period. It requests a small receive buffer and stops after one padded event. Wait for at least two comments' worth of queued server bytes. A waiting POST must complete with 204 between 2,999 and 4,000 ms from the first request. Check the abandoned response was interrupted and the listener then drains.
2. **Finite.** With two slots, a 45,000 ms budget and a 100 ms period, hold a padded reader open as before. A second reader must receive 316 events spanning more than 30 seconds, then the last chunk before the budget. Check 204 on the same socket and a fresh one. The stalled peer stays open. Its queue must exceed a comment at both samples. Stop must report `TimedOut` within 950–2,000 ms for 1,000 ms grace. Reject a successful ending on the stalled socket.
3. **Cooperative.** Omit the count. After receiving 316 events over more than 30 seconds, request stop. Require `Drained`, any additional consecutive events, the last chunk and EOF. The quick version substitutes 5 ms periods and 8,000 ms budgets for steps 2 and 3 and skips the duration assertion.

The [body observer](stream.py) checks numbered SSE data across HTTP chunk boundaries. It expects the framing this endpoint emits, with no extensions or trailers. [Tests](test_stream.py) split two events at every byte and distinguish incomplete output from invalid framing. The generic HTTP decoder previously accepted a wrong chunk delimiter. Even a decoder that returns all expected content can miss a wire error.

### One Linux replay

The [example hosts](https://github.com/davidfowl/wirelab/commit/5af453d) used .NET SDK 11.0.101, Blood and native Rattle. Rattle used cached dependencies and fresh entry actions, with native verdict SHA-256 `ddf28dbec237665b67be163c6cecae94f08a20fba47b2b8e64cf6008c8dbab7e`. The default control failed again after 278, 296 and 298 events respectively. The rows below show the [strict replay](https://github.com/davidfowl/wirelab/commit/a425446) of the first two schedules in sequence and a [separate cooperative replay](https://github.com/davidfowl/wirelab/commit/bad2f4e) with the three hosts running concurrently. Times are client observations in milliseconds.

| Host | Waiting POST | Finite first to last event | Terminal from request | Blocked stop | Open first to event 315 | Cooperative stop |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| .NET 11 | 3,171 | 31,840 | 31,858 | 1,024 | 32,902 | 330 |
| Blood | 3,124 | 32,320 | 32,321 | 1,048 | 32,005 | 119 |
| Native Rattle | 3,166 | 31,755 | 31,755 | 1,022 | 32,266 | 118 |

| Finite trial | Active process CPU, ms | Midpoint / end RSS, KiB | Stalled server queue at both samples, bytes |
| --- | ---: | ---: | ---: |
| .NET 11 | 1,306 | 39,004 / 40,584 | 2,811,904 |
| Blood | 436 | 1,848 / 1,848 | 2,811,904 |
| Native Rattle | 152 | 1,072 / 1,076 | 2,811,904 |

The producers write sequentially and reuse a frame per subscription. Slots, event size and lifetime are bounded. RSS includes runtime costs. TCP buffers are separate. CPU covers both connections from readiness through the fresh POST, excluding stop. These shared-machine samples cannot establish a process memory ceiling, rank implementations, timestamp server admission or tell which exact write was waiting in the kernel.
