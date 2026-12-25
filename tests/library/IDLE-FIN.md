# How long can a client still see an idle connection?

[Issue #131](https://github.com/davidfowl/http11/issues/131) describes a reuse race. A client still sees an open connection when the server has decided to end it. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) allows either side to close a connection at any time. The ten-second idle limit is a local choice shared by our three hello servers.

## Reproduce

Build the [three hello examples](README.md#application-boundary-tests) in a clean checkout. Use the native Rattle build and check its verdict before running.

```sh
source env.sh
cmp src/rattle/bazel-bin/hello{,.verdict}
python tools/netns.py python -m tests.library.idle_fin --runs 4 --reuse
```

If Linux denies network namespaces, reserve ports 18096–18098 and omit `tools/netns.py python`. The [driver](idle_fin.py) uses the shared port locks. Each round opens one fresh connection per host in parallel, sends `GET / HTTP/1.1\r\nHost: a\r\n\r\n` and verifies the complete fixed-length 200 reply. Time zero in the table is ten seconds after that client read the reply. All offsets use the same monotonic clock.

* For a silent client, `last_unreadable_ms` is the last time a nonblocking check still found no readable data or EOF. The driver samples every 5 ms after the limit, subject to scheduling. It timestamps **before** each check. A missing value means the observer obtained no lower bound. `eof_offset_ms` is the time the reader actually saw EOF.
* Each optional reuse trial waits to +20, +60 or +100 ms on a separate connection. If the socket is already readable, the driver requires EOF. Otherwise it records the actual send offset and tries the same GET once. The close can race the send. The GET itself can wake the server, so its timing stays out of the silent trials.

The [existing passive gate](deadlines.py) requires a silent close at 9.5 s or later and before 13.5 s. The command fails on a gate miss, a transport error or an unexpected reply. A second GET followed by EOF without a reply remains visible in the output, even when the gate passes. This diagnostic sets no new tolerance.

## Direct loopback on 25 December 2026

[Driver d5c049a](https://github.com/davidfowl/http11/commit/d5c049a) on shared Linux 6.18.64 x86-64 with a four-CPU quota and .NET SDK 11.0.101. The three servers used existing builds. The library and hello sources were unchanged from `9ff9324` through the test base `44ac3dc`. SHA-256 prefixes identify the actual binaries.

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

In the seven cells with EOF alone, the client skipped the second GET. These trials cover direct clients only. [The proxy comparison](../../comparison/proxies/README.md#interruptions-and-many-clients) exercises a different deadline and topology. The choice of a production change remains open in [#131](https://github.com/davidfowl/http11/issues/131).
