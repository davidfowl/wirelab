[Scale comparisons](../README.md#replay-the-scale-comparisons)

# A second event-driven comparison

How much CPU does a small GET cost when the server can share the
stored bytes? This loopback application runs Hyper 1.13.1 with HTTP/1
enabled, using the same version as the [client](../../clients/hyper/).
It is a benchmark peer. WireLab's servers do not link it.

The [handler](src/main.rs) collects each PUT up to 16 MiB before
taking the write lock. The first PUT creates a value (201), later PUTs
replace it (204). GET takes a shared reference to an immutable value
under the read lock and releases the lock before sending. A replacement
can leave an older value alive while its readers finish. The upload cap
applies per body. There is no aggregate memory or connection bound here.

The [driver](../requests/) alternates each upload with an exact GET on
the same connection. It also measures 50 fields and a new connection
through EOF. The [active](../active/) and [idle](../idle/) drivers use a
three-byte value. These are application comparisons. For example, nginx
serves a file, while Hyper keeps the value in memory.

## Reproduce

Follow the [build and capture commands](../README.md#replay-the-scale-comparisons).
Run the release binary directly as `hyper-store PORT` for a single listener.
The matrix launches a new process on an ephemeral loopback port for each
trial. For a single suite, give the runner `--hyper PATH` and its report
`--with-hyper`. The matrix supplies both automatically.

Five rounds cover 100 active trials, 150 idle trials and 450 request
trials. Each schedule includes two launches of the same four-worker nginx
build. The ten extra .NET settling trials still compare only C# and
Kestrel. Replay checks the schedule independently of the server names in
the input, so removing a server cannot turn a new run into a legacy run.
