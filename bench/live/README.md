# How long does a healthy stream last?

Build the [three applications](../../examples/live). From the repository root on Linux, run

```sh
python -m bench.live --fill csharp blood rattle
```

The driver launches a fresh loopback process for each run. The mixed run holds four event subscriptions, leaves one reader behind, interrupts a fifth subscription and keeps a raw echo connection open without consuming more output. A poller waits while a publisher on another socket sends binary data. A second poll must time out. For duplex the client withholds the next chunk until the entire previous piece comes back. A buffered echo cannot pass. Native Rattle reports duplex unsupported pending [#83](https://github.com/davidfowl/http11/issues/83).

The Upgrade client first checks raw bytes sent with the HTTP head and again after receiving 101. Then it stops reading, sends up to 16 MiB and records the first 100 ms wait for socket writability. The reported bytes include kernel buffers. A send wait alone cannot distinguish server backpressure from an unscheduled client or worker. The client disconnects before shutdown.

The driver checks every expected event, requests a graceful stop with the streams open and requires the last chunk from every remaining subscription. It checks the process reports `Drained` separately. With `--fill` a second run holds one event stream per slot. To increase the load, pass for example `--slots 32 --streams 28 --events 10`. Reserve four slots for independent traffic in the mixed run.

## What did one run show?

At [1154a12](https://github.com/davidfowl/http11/commit/1154a12) each of 36 subscriptions received four consecutive events and the final chunk. All three stalled writers produced an observed send wait. Each full trial used eight slots. The table reports process CPU during the active interval in milliseconds and process high-water RSS before stop in KiB. Startup and stop CPU are outside this interval. RSS includes startup.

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

The second command gives each application 33 seconds to keep emitting events 100 ms apart. It exits nonzero for a premature end. The JSON lines retain every event time relative to the response head. On a repeat run of [1154a12](https://github.com/davidfowl/http11/commit/1154a12) each client saw EOF at a chunk boundary without the required last chunk.

| Host | Events | EOF, ms | Next poll returned 204, ms | Drain, ms |
| --- | ---: | ---: | ---: | ---: |
| .NET 11 | 278 | 30055.70 | 503.44 | 138.69 |
| Blood | 282 | 30103.07 | 566.21 | 152.90 |
| Native Rattle | 289 | 30052.13 | 505.49 | 4.17 |

Each listener remained useful and later drained. Each earlier stream was incomplete under [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8). The reader had been keeping up. Sending another event did not renew the total write budget. [#127](https://github.com/davidfowl/http11/issues/127) tracks the service policy for longer responses. Keep this failed run visible when comparing any change.
