# Can another client finish during a duplex upload?

The [two-worker listener](main.blood) echoes each byte as one flushed chunk. The client sends a fixed-length POST head, waits for the chunked 200 head, sends `a`, waits for a complete one-byte chunk, then sends `b`. It checks the second echo, terminal chunk and EOF. Each POST uses a fresh TCP connection.

The [driver](run.py) repeats this with one worker already waiting for the second byte of another POST. It stops the listener through the free worker while that first upload is still paused. The 250 ms grace period expires before the 30 s upload deadline. The paused client must see EOF with no terminal chunk and the server must report one cancelled exchange. Without the paused upload the same stop must drain cleanly. Both runs check the exact number of completed exchanges, including the stop request.

From the repository root on Linux, run the correctness check first.

```sh
source env.sh
(cd bench/blood/duplex && mkdir -p bin && blood check && blood lint && blood build -o bin/progress)
python -m bench.blood.duplex.run
python -m bench.blood.duplex.run --trials 4 --requests 128 > /tmp/duplex.csv
```

Each trial starts two fresh processes and alternates their order across trials. Each process warms up with 64 POSTs before measurement. Divide `cpu_ns` by 1,000 and by `requests` for server CPU microseconds per POST. The driver records server process RSS in KiB after the last measured reply, before shutdown. Wall time includes connection setup, client validation, delayed acknowledgements and EOF. These small loopback exchanges measure the cost of a waiting peer and fresh connections together. They do not establish sustained capacity.

## Which direction can block?

The [shared loopback suite](../../../tests/server/duplex_progress/) runs these schedules on .NET 11 and Blood. It includes serialized controls and a bounded model of both socket queues.

The untimed driver also asks the listener to send an 8 MiB chunk and drain an 8 MiB request concurrently. The peer waits for the first response byte, then uploads everything before reading the rest. It requests 128 KiB socket buffers. Two further runs stop opposite sides of that exchange.

* A peer supplies a two-byte request and holds the response window closed. A second client must finish while the write is pending. After one second the writer expires. The application checks that the failed read/write pair left its destination prefix intact.
* A peer reads one output byte and ends its upload early. The host must report rejection before the peer drains the partial response. In both cases the peer sees only a prefix of the declared chunk followed by EOF.

On Linux the driver also reduces the child process limit to 64. Blood then exposes 14 carriers. The listener leaves four for the host and uses one to watch quiet connections. It serves four simultaneous duplex clients and refuses a fifth configured worker. This checks admission on one listener. It does not reserve capacity across independently started listeners.

## Four paired trials

[Raw measurements](results.csv) on Linux with four CPUs of quota, build [8bdf43c](https://github.com/davidfowl/wirelab/commit/8bdf43c). Each row below summarizes four fresh processes with 128 measured requests each.

| Other worker | Median server CPU µs/POST (range) | Median elapsed µs/POST | Median final RSS KiB |
|---|---:|---:|---:|
| Free | 662 (167–800) | 939 | 1,788 |
| Paused after first echo | 260 (198–390) | 498 | 1,788 |

All 1,024 measured requests completed. The free-worker CPU range spans the entire paused range. These samples establish progress with one paused client. They cannot establish that pausing a client makes the server faster. RSS excludes kernel socket memory and is a snapshot after the small exchanges. The 8 MiB fixture runs separately.
