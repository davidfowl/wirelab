[Performance experiments](../README.md) / [Architecture](../../docs/ARCHITECTURE.md)

# What happens with large replies and many connections?

**How many clients are asking for a reply?** The tables below keep
four GETs in flight. The [active-client comparison](active/) releases
100 or 1,000 clients together on warmed sockets. It checked 890,000
replies. Repeating the same nginx build reversed the throughput
comparison with C# and Rattle at 1,000 clients. Blood is missing at
1,000 clients there and in the idle series, because it could not hold
that many connections when we recorded them.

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

## All servers

Medians of 10 rounds in random order, four requests in flight. [All 400 trials](watch.csv) passed. Blood and Rattle ran 8 workers in every case.

| Requests per second | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| nginx, 1 process | 135,658 | 50,968 | 3,476 | 99,204 | 89,731 |
| nginx, 4 workers | 93,852 | 56,668 | 5,685 | 63,538 | 62,810 |
| Rattle | 86,854 | 70,014 | 6,520 | 78,600 | 95,179 |
| Blood | 93,007 | 49,935 | 5,874 | 95,386 | 89,704 |
| Go | 53,565 | 28,726 | 6,703 | 51,902 | 50,226 |
| Node | 58,825 | 55,229 | 4,872 | 54,842 | 51,128 |
| C# | 52,956 | 34,360 | 5,784 | 57,766 | 56,820 |
| Kestrel | 35,308 | 15,600 | 2,295 | 34,137 | 32,654 |

| CPU µs per request | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | Memory with 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| nginx, 1 process | 6.7 | 12.6 | 280 | 8.2 | 8.8 | 4 MB |
| nginx, 4 workers | 9.9 | 15.4 | 299 | 14.6 | 13.9 | 9 MB |
| Rattle | 11.7 | 16.5 | 246 | 9.6 | 8.5 | 2 MB |
| Blood | 7.6 | 14.4 | 279 | 7.3 | 7.7 | 2 MB |
| Go | 27.3 | 62.8 | 260 | 29.0 | 30.1 | 41 MB |
| Node | 16.2 | 16.5 | 220 | 17.6 | 19.5 | 82 MB |
| C# | 37.5 | 51.7 | 259 | 34.7 | 35.5 | 88 MB |
| Kestrel | 63.6 | 152 | 1,218 | 64.1 | 67.3 | 109 MB |

**What changed.** Blood and Rattle used a thread per connection until [#270](https://github.com/davidfowl/wirelab/issues/270). Medians of the last build before the change and the first one after it, from two separate runs:

| | Requests per second | CPU µs per request | Memory |
|---|---:|---:|---:|
| Rattle, 1,000 open | 54,039 → 75,494 | 23.0 → 10.1 | 56 → 1.6 MB |
| Blood, 1,000 open | cannot → 85,312 | cannot → 7.9 | cannot → 2.0 MB |
| Blood, 100 open | 69,047 → 100,558 | 16.9 → 7.2 | 16 → 1.9 MB |
| Blood, 3 B | 83,354 → 95,883 | 14.1 → 7.5 | |
| Blood, 1 MiB | 6,636 → 5,977 | 238 → 275 | |

Earlier runs are in [quiet.csv](quiet.csv) and [trials.csv](trials.csv).

## Where are we behind?

- **Slow clients.** These connections rest for some milliseconds and then send whole requests. This benchmark does not show slow ones. They need no worker in Blood and Rattle, unless a handler streams ([#291](https://github.com/davidfowl/wirelab/issues/291)). nginx has no such limit.
- **Small replies in Blood.** Since slow readers stopped holding a worker, a small reply on one of four connections costs about 5% more CPU. At 1,000 connections there is no difference. These tables are older than that change.
- **Large replies in Blood.** At 1 MiB it became about 10% slower and uses about 15% more CPU than before the change. At 64 KiB it serves about 30% fewer requests than Rattle, for less CPU. One worker does much of the work, as in nginx.
- **C#** holds 1,000 connections in less memory than Kestrel, but uses more than twice the CPU of nginx for small replies. [Most of it is thread hand-off](../csharp/threadpool).

## What this does not show

- One machine with four CPUs, on loopback, with the client on the same CPUs. Ranges of the closest servers overlap, so treat differences under about 10% as ties.
- nginx sends a file with `sendfile`. The others send bytes they hold in memory. One nginx process filled its one CPU at 1 MiB, which is why four workers are here too.
- Open connections took turns and each rested for some milliseconds. None was slow, and none stayed silent for long.
- Our servers close a connection after 100 requests and nginx after 1,000. The client opens a new one and the cost is included. With 1,000 open none reached the limit.
- C# got as many slots as connections, plus 24. Its default is 128. Blood and Rattle allow 512 connections on 8 workers by default, and 1,024 here with 1,000 open.
- Kestrel runs the store's `Results.Bytes` handler. Another way of writing may cost less.
- Each trial lasts about a second. [Sustained load](../soak) is measured separately.

Memory is what the process holds after the last request, with shared pages counted once. 1 MB is 1,024 KiB.

[Run it](run.py): `python -m bench.scale.run --go-origin PATH --nginx PATH`. Add `--server Rattle` to measure only some
