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
