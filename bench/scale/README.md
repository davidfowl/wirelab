[Performance experiments](../README.md) / [Architecture](../../docs/ARCHITECTURE.md)

# What happens with large replies and many connections?

**How many clients are asking for a reply?** The tables below keep
four GETs in flight. The [active-client comparison](active/) releases
100 or 1,000 clients together on warmed sockets. It checked 890,000
replies. Repeating the same nginx build reversed the throughput
comparison with C# and Rattle at 1,000 clients. Blood cannot hold
1,000 connections on four CPUs.

[What does an idle connection cost?](idle/) compares an empty
listener, a pause on up to 10,000 warmed sockets and the next
GET on each. After a separate 100-client burst we sampled memory
at 1, 10 and 60 seconds and checked a fresh GET.

[Can the next GET return a stale value?](requests/) checks every
byte after 4,050 fixed or chunked uploads. It also compares one
field with 50 and times a fresh connection through EOF.

## Replay the scale comparisons

From the repository root, `python -m bench.scale.matrix` checks the
tracked active, idle, recovery and request series. It reports all four
even if one fails. The historical four-sender results below use
different concurrency and clock boundaries and stay separate.

For fresh measurements, follow the [build steps](active/#reproduce)
through the native store build. Use a new output directory. Capture
runs each series in sequence for five rounds. The multi-server series repeat
four-worker nginx as a control. Capture ends with replay. The checked-in
series were captured individually. Allow time for the quiet periods
and 60-second recovery samples.

```sh
python tools/netns.py python -m bench.scale.matrix --capture "$job/results" --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx"
python -m bench.scale.matrix --replay "$job/results"
```

A successful replay validates the records. It leaves unsupported
workloads visible, including Blood at 1,000 connections. See the
[release criteria](../../docs/READINESS.md#production-exit-criteria)
for the additional deployment evidence.

## Rattle since quiet connections need no thread

[#270](https://github.com/davidfowl/wirelab/issues/270) changed [who waits for a quiet connection](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). We measured Rattle and nginx again, 10 rounds in random order. [All 150 trials](quiet.csv) passed. Rattle ran 8 workers in every case.

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| **Requests per second** | | | | | |
| nginx, 1 process | 101,665 | 48,252 | 3,024 | 82,398 | 68,389 |
| nginx, 4 workers | 77,516 | 52,897 | 5,121 | 58,611 | 56,449 |
| Rattle | 81,782 | 64,330 | 5,611 | 73,699 | 77,089 |
| **CPU µs per request** | | | | | |
| nginx, 1 process | 8.7 | 13.6 | 325 | 10.3 | 12.0 |
| nginx, 4 workers | 12.2 | 16.7 | 325 | 16.1 | 15.8 |
| Rattle | 12.5 | 17.8 | 284 | 10.2 | 10.0 |
| **Memory after the run, MB** | | | | | |
| nginx, 1 process | 3.1 | 3.1 | 3.1 | 3.2 | 3.6 |
| nginx, 4 workers | 9.0 | 9.0 | 9.0 | 9.0 | 9.5 |
| Rattle | 1.2 | 1.8 | 6.5 | 1.4 | 1.6 |

A second run compared the last thread-per-connection build with the new one, eight rounds each. With 1,000 open connections it went from 54,039 to 75,494 requests per second, from 23.0 to 10.1 µs and from 56.1 to 1.6 MB. With four connections it went from 83,100 to 88,011, which is close to a tie.

These connections rest for some milliseconds between requests and then send whole ones. A slow upload or a slow reader still holds one of the 8 workers. nginx has no such limit, and this benchmark does not show it.

## All servers, before that change

Medians of 10 rounds in random order, four requests in flight, all 390 trials passed:

| Requests per second | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| nginx, 1 process | 95,110 | 45,865 | 2,766 | 81,386 | 65,226 |
| nginx, 4 workers | 73,063 | 50,633 | 4,694 | 58,742 | 53,266 |
| Rattle | 77,638 | 55,147 | 5,426 | 61,036 | 49,919 |
| Blood | 71,368 | 45,937 | 5,392 | 59,973 | cannot |
| Go | 45,880 | 23,488 | 5,392 | 44,638 | 41,834 |
| Node | 45,844 | 40,627 | 3,680 | 41,697 | 37,032 |
| C# | 38,698 | 26,338 | 4,600 | 40,012 | 36,244 |
| Kestrel | 30,188 | 12,581 | 2,006 | 28,464 | 25,619 |

| CPU µs per request | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | Memory with 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| nginx, 1 process | 9.3 | 14.7 | 357 | 10.5 | 12.7 | 4 MB |
| nginx, 4 workers | 12.7 | 18.0 | 354 | 16.1 | 16.9 | 9 MB |
| Rattle | 13.3 | 20.5 | 293 | 17.3 | 24.4 | 56 MB |
| Blood | 16.6 | 26.0 | 289 | 19.8 | cannot | |
| Go | 33.2 | 76.3 | 318 | 34.4 | 37.5 | 41 MB |
| Node | 21.2 | 24.4 | 293 | 23.6 | 27.1 | 82 MB |
| C# | 49.1 | 64.4 | 323 | 46.7 | 52.2 | 85 MB |
| Kestrel | 70.3 | 182.2 | 1,372 | 72.8 | 82.8 | 112 MB |

## Where are we behind?

- **Connections.** Blood gives every open connection a thread, as Rattle did in the tables above. That cost Rattle about 55 KiB of memory for each, and about 80% more CPU per request with 1,000 open than with 4. Blood stops at [190 on four CPUs](../../src/blood/README.md#how-many-workers-can-i-ask-for). nginx serves them all from a few event loops.
- **C#** has no such thread and holds 1,000 connections in less memory than Kestrel, but uses more than twice the CPU of nginx for small replies. [Most of it is thread hand-off](../csharp/threadpool).

## What this does not show

- One machine with four CPUs, on loopback, with the client on the same CPUs. Ranges of the closest servers overlap, so treat differences under about 10% as ties. [Every trial](trials.csv) has the raw numbers.
- nginx sends a file with `sendfile`. The others send bytes they hold in memory. One nginx process filled its one CPU at 1 MiB, which is why four workers are here too.
- Open connections took turns and each rested for some milliseconds. None was slow, and none stayed silent for long.
- Our servers close a connection after 100 requests and nginx after 1,000. The client opens a new one and the cost is included. With 1,000 open none reached the limit.
- In the last tables our servers got as many slots as connections, plus 24. The defaults are 128 for C#, 8 for Blood and 512 connections on 8 workers for Rattle.
- Kestrel runs the store's `Results.Bytes` handler. Another way of writing may cost less.
- Each trial lasts about a second. [Sustained load](../soak) is measured separately.

Memory is what the process holds after the last request, with shared pages counted once. 1 MB is 1,024 KiB.

[Run it](run.py): `python -m bench.scale.run --go-origin PATH --nginx PATH`. Add `--server Rattle` to measure only some
