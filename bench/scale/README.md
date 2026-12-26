[Performance experiments](../README.md) / [Architecture](../../docs/ARCHITECTURE.md)

# What happens with large replies and many connections?

**Large replies: Rattle and Blood keep up with nginx. Many connections: nginx is well ahead.** nginx used 9 MB for 1,000 connections. Rattle used 56 MB, and Blood cannot hold that many on four CPUs.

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

- **Connections.** Rattle and Blood give every open connection a thread. That costs Rattle about 55 KiB of memory for each, and about 80% more CPU per request with 1,000 open than with 4. Rattle stops at 1,024 connections. Blood stops at [190 on four CPUs](../../src/blood/README.md#how-many-workers-can-i-ask-for). nginx serves them all from a few event loops.
- **C#** has no such thread and holds 1,000 connections in less memory than Kestrel, but uses more than twice the CPU of nginx for small replies. [Most of it is thread hand-off](../csharp/threadpool).

## What this does not show

- One machine with four CPUs, on loopback, with the client on the same CPUs. Ranges of the closest servers overlap, so treat differences under about 10% as ties. [Every trial](trials.csv) has the raw numbers.
- nginx sends a file with `sendfile`. The others send bytes they hold in memory. One nginx process filled its one CPU at 1 MiB, which is why four workers are here too.
- Open connections took turns and each rested for some milliseconds. None was slow, and none stayed silent for long.
- Our servers close a connection after 100 requests and nginx after 1,000. The client opens a new one and the cost is included. With 1,000 open none reached the limit.
- Our servers got as many slots as connections, plus 24. Their defaults are 128 for C# and 8 for Blood and Rattle.
- Kestrel runs the store's `Results.Bytes` handler. Another way of writing may cost less.
- Each trial lasts about a second. [Sustained load](../soak) is measured separately.

Memory is what the process holds after the last request, with shared pages counted once. 1 MB is 1,024 KiB.

[Run it](run.py): `python -m bench.scale.run --go-origin PATH --nginx PATH`
