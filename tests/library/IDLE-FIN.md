# How long can a client still see an idle connection?

[Issue #131](https://github.com/davidfowl/wirelab/issues/131) describes a reuse race. A client still sees an open connection when the server has decided to end it. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) allows either side to close a connection at any time. The ten-second idle limit is a local choice shared by our three hello servers.

## Reproduce

Build the [three hello examples](README.md#application-boundary-tests) in a clean checkout. Use the native Rattle build and check its verdict before running.

```sh
source env.sh
cmp src/rattle/bazel-bin/hello{,.verdict}
python tools/netns.py python -m tests.library.idle_fin --runs 4 --reuse
```

If Linux denies network namespaces, reserve ports 18096–18098 and omit `tools/netns.py python`. The [driver](idle_fin.py) uses the shared port locks. Each round opens one fresh connection per host in parallel, sends `GET / HTTP/1.1\r\nHost: a\r\n\r\n` and verifies the complete fixed-length 200 reply. Time zero in the table is ten seconds after that client read the reply. All offsets use the same monotonic clock.

* For a silent client, `last_unreadable_ms` is the last time a nonblocking check still found no readable data or EOF. The driver samples every 5 ms after the limit, subject to scheduling. It timestamps **before** each check. A missing value means the observer obtained no lower bound. `eof_offset_ms` is the time the reader actually saw EOF.
* With `--reuse`, first require a successful second GET at −2,000 ms. We record times just before and after the send. A client that cannot finish sending before ten seconds from its first GET fails this control as inconclusive. Then try +20, +60 and +100 ms on separate connections. If the socket is already readable, the driver requires EOF. Otherwise it records the actual send offset and tries the same GET once. The close can race the send. The GET itself can wake the server, so its timing stays out of the silent trials.

The [existing passive gate](deadlines.py) requires a silent close at 9.5 s or later and before 13.5 s. The command fails on a gate miss, a transport error or an unexpected reply. A second GET followed by EOF without a reply remains visible in the output, even when the gate passes. This diagnostic sets no new tolerance.

## Direct loopback on 25 December 2026

[Driver bba1227](https://github.com/davidfowl/wirelab/commit/bba1227) on shared Linux 6.18.64 x86-64 with a four-CPU quota and .NET SDK 11.0.101. The three servers used existing builds. The library and hello sources were unchanged from `dcbaf0c` through the test base `aaecd69`. SHA-256 prefixes identify the actual binaries.

| C# Example.dll | C# Http11.dll | Blood hello | Rattle hello and verdict |
| --- | --- | --- | --- |
| `ac64c882059d8781` | `188d615f57ffc822` | `efeaf4fd228de97a` | `5612ad51ad6458f9` |

Each cell gives the last unreadable check and the observed EOF, in milliseconds. A dash means no lower bound.

| Silent round | C# | Blood | Native Rattle |
| --- | ---: | ---: | ---: |
| 1 | 16.5 → 20.3 | — → −0.45 | 220.9 → 224.5 |
| 2 | 248.5 → 288.6 | — → 85.8 | 224.5 → 244.1 |
| 3 | — → 11.3 | — → −0.6 | 154.2 → 155.1 |
| 4 | — → 2.3 | — → 2.4 | 223.0 → 227.6 |

**All twelve passed the existing gate.** On all four Rattle connections EOF was still unavailable more than 150 ms after the client’s estimated limit. C# also had one observation above 240 ms. Blood’s 85.8 ms observation has no lower bound, so a late client wakeup remains possible. Small negative offsets can occur when the server starts its timer before the client finishes reading.

A delayed reader can move both its reference time and the moment it notices EOF. The lower bound only establishes that this client still lacked an EOF signal at that point. The observations do not tell us when the server started its timer, when its worker ran, when FIN left the server or why the connection ended. Four samples on a shared host cannot set a production tolerance or establish a kernel timer cause.

### Sending a second GET on the same connection

The driver reports `second reply` only after another complete 200 with the exact expected body. A separate `EOF without second reply` means the socket appeared unreadable immediately before the send, then closed without returning a byte. It does not establish whether the server processed the GET.

| Target (ms) | C# | Blood | Native Rattle |
| --- | --- | --- | --- |
| +20 | EOF at +17.8 | EOF at +4.4 | Sent at +30.4, EOF at +32.4 without a reply |
| +60 | EOF at +25.3 | EOF at +8.3 | Sent at +69.5, EOF at +70.8 without a reply |
| +100 | EOF at +2.3 | EOF at +1.0 | EOF at +57.7 |

In the seven cells with EOF alone, the client skipped the second GET. These trials cover direct clients only. [The proxy comparison](../../comparison/proxies/README.md#interruptions-and-many-clients) exercises a different deadline and topology. The original driver ran these three probes without the predeadline control.

## What changed in the Rattle listener?

### First experiment with poll before every empty read

An independent baseline replay at [3e411e5](https://github.com/davidfowl/wirelab/commit/3e411e5) still lacked EOF at +244.5 ms. It arrived at +248.2 ms. The client sent two additional GETs in separate trials at +49.6 and +68.7 ms and got EOF without a reply both times.

A blocking read with `SO_RCVTIMEO` can wake after the absolute deadline. The [first-byte experiment](https://github.com/davidfowl/wirelab/blob/72e1ab1/src/rattle/src/phase.rs) checks the connection's input buffer first. With nothing buffered it waits for [TCP readability](../../src/rattle/src/shutdown.rs) using Linux `poll`. It issues the usual timed read only on readiness. The slot stays idle across interruptions. The same clock still governs the read and the rest of the head. Transport callbacks supplied by a host retain their own wait policy.

The [Go server](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2290-L2331) can release buffers while idle and give the next header a fresh deadline. We kept our existing single budget and retained buffers. Go's [TestServerIdleTimeout](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L5906-L5958) checks successful reuse before expiry and a different connection afterward. We read that test and added the before-expiry control to our direct socket observer. We did not run the Go test. Using a socket directly lets us see a late close even when an HTTP client might retry.

### Replay on the changed build

Native Rattle hello `53ac36aab851878f` matched its verdict. The native actions used fresh application and library builds, a checked Bazel action graph and cached typed dependencies. The two repeats used loopback ports 18296–18298 while another checkout held the ordinary ports. These are individual observations under compiler load.

| Silent EOF after nominal expiry, ms | C# | Blood | Native Rattle |
| --- | ---: | ---: | ---: |
| Original observer, new Rattle | 107.5, 2.1, 4.7, 11.8 | 31.1, 1.7, 14.8, 1.0 | 11.8, 11.1, 4.4, 11.9 |
| With predeadline control | 279.5, 40.5, 33.1, 45.0 | −2.9, −22.4, 1.2, 1.8 | 10.8, 0.7, 40.0, 24.3 |

All three hosts returned a second 200 around eight seconds. Both rounds saw Rattle EOF before the client attempted any late GET. In a separate checkout, a split POST started at 8.000 seconds and finished at 8.065 seconds with a pipelined GET behind it. A trace of three requests together showed one 128-byte read and no extra poll for the buffered requests. A separate partial next head started after six seconds and still expired around ten seconds.

**Keep the mixed results.** The independent baseline and first changed run both exited 1. The C# connection reset on the +20 ms probe after actual sends at +36.6 and +37.2 ms. On the repeat, C# returned EOF at +74.5 ms without a response to the GET sent at +29.1 ms. That last schedule passes the passive gate. [#137](https://github.com/davidfowl/wirelab/issues/137) tracks the C# observations. The Rattle improvement is a sample, with no guarantee about proxy retries, scheduling tails or other kernels.

## One short receive before poll

**Since [#270](https://github.com/davidfowl/wirelab/issues/270)** the public listener no longer polls after the short receive. The worker gives the connection back and [an epoll set waits for the balance](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). The rest of this section describes the version before. The deadline is the same.

The [second candidate](../../src/rattle/src/phase.rs) keeps the first read cheap for a prompt client. With a head budget over 100 ms, the worker arms one receive for at most 100 ms, further limited by the remaining time. A successful read still checks the original deadline. On a receive timeout (Linux EAGAIN) or interruption, the worker consults the same clock, polls for the remaining time and arms a normal timed read on readiness. A timeout-setup failure, EOF or terminal read error ends the attempt. Buffered bytes skip the wait. A budget of 100 ms or less goes directly to poll.

The native hello at `f2028de` (`2d5cf8143c4231ee`) ran alongside Blood `7150588eec6d1bb4` and .NET 11 Example `22796ec9d639dbb3` with Http11 `c20f84c39b59642e` on loopback ports 18296–18298. Linux x86-64 with four CPUs of quota, concurrent builds. These are [observed EOF times](../../bench/idle_fin/results/timing.jsonl) relative to the estimated limit. The clocks at the client and the server start at different events.

| Server | Silent EOF offsets, ms | Reuse around 8 seconds | +20, +60, +100 ms checks |
| --- | --- | --- | --- |
| C# | 66.2, 26.3, −2.1, 30.4 | Second 200 | EOF before all three sends |
| Blood | 12.0, 41.4, 4.1, −7.3 | Second 200 | EOF before all three sends |
| Native Rattle | 15.2, 7.3, 7.2, 10.3 | Second 200 | EOF before all three sends |

The first native server replay reported `shutdown.olderFixed.finish` as inconclusive because reader setup consumed the separation between deadlines. The unchanged repeat passed 374 schedules including all 24 shutdown schedules. Both runs passed 3,486 handoffs and 48 request-body schedules. The server replay excludes client profiles.

An independent checkout matched all 60 native input hashes and both the hello and handler binaries to their verdicts. A split POST at 8.002 and 8.083 seconds followed by a pipelined GET returned two complete 200 responses. Another client sent only the first byte after six seconds and saw EOF at 10.038 seconds. The first byte did not buy ten more seconds.

The [handler check](head_timeline.py) uses a 300 ms deadline in each of two server modes. On a silent peer the socket timer expired and the next polls requested 197 and 165 ms. The server shut down output at 301.9 and 301.3 ms after accept. Injecting a delay into a successful read gave a 200 at 150 ms and a header timeout at 450 ms. This separates a receive cap from a head deadline. All 22 schedules and both idle preflights passed on native handler `4259cee002431a51`. The [compiled call-site check](https://github.com/davidfowl/wirelab/blob/0855ab3/verification/head_refill.py) found one shared reader in the two modes with 12 symbolic paths and two distinct refill traces.

A reviewer found that an observer could count 207 ms between accept and arming the socket toward a supposedly successful 300 ms wait. We cannot locate the phase origin exactly between those two timestamps. The idle witness now requires a full interval even from the later marker. A shorter observation is inconclusive. A real 101 ms limit can expire during the first receive alone, with no subsequent poll. The 300 ms schedule specifically requires evidence of the fallback. It cannot classify every possible budget or scheduling delay.

[See the CPU, latency and system call comparisons](../../bench/idle_fin). No wake-up interval is guaranteed by these measurements.

### What can we check independently of the scheduler?

```sh
lean lean/IdlePoll.lean
python evidence/check-head-timeline.py
python -m tests.library.head_timeline
```

* [Lean](../../lean/IdlePoll.lean) checks rounding a positive wait up to whole milliseconds and capping it at the largest signed 32-bit timeout. Even at that cap the next wait spends the original balance. Successful admission requires the final read to return strictly before expiry.
* The [Rattle proof](../../src/rattle/proofs/Lib.antt) establishes the syscall wrapper's buffer precondition for one initialized entry. The arithmetic proof assumes monotonic samples and the stated conversion. It does not check the compiler's arithmetic, Linux wake-up time or the peer.
* [Scripted compatibility reads](rattle/first_byte.rs) exercise interruptions, buffered successors, errors and a wait that moves between workers. Nine altered builds each fail their own tests, such as one that renews the deadline on a move. Native [handler traces](head_timeline.py) check real calls separately.

### Earlier compiled checks on the poll-first experiment

At `bc655a7`, an independent reviewer matched all 60 declared source snapshot hashes to the build inputs and compared the two tested executables with their verdicts. The native handler digest starts with `090b6404df44bb73`. The [compiled reader check](https://github.com/davidfowl/wirelab/blob/0855ab3/verification/head_refill.py) follows the buffered and streaming entries to the same refill routine. It checks the new readiness branch, including retry, and still rejects an older caller that ignored the first read result. The previous checker relied on an older stack layout and also failed on the baseline adapter. This check depends on the pinned compiler's code layout. It does not identify the indirect callback or prove the Linux scheduler.

```sh
python conformance/suite.py conformance/project.json --servers-only "Native Rattle"
```

Both modes reached one reader with eight symbolic paths and two distinct refill traces. Lean replay passed for each mode. The server replay passed 374 schedules, 48 body schedules and 3,486 handoffs. The first 18 real traces passed too. Replacing a successful poll's budget with 30 seconds or renewing it after interruption exposed a gap in the original observer. The stricter check rejects both changes in the saved traces while accepting the originals.

Faster idle notification has a cost. See the [paired CPU and latency measurements](../../bench/idle_fin). The poll-first candidate took one extra syscall per serial GET with no read-ahead. The second candidate avoids that wait on prompt requests. None of the timings above establish a general performance advantage.

On the first run with the stricter observer, the early-close check received response bytes under load. All 18 traces passed unchanged on the next full run. This timing result remains unresolved. The broader interop suite also still expects a different status for repeated transfer codings ([#139](https://github.com/davidfowl/wirelab/issues/139)).
