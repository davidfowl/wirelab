# Does a fresh GET tell us if a restart worked?

In all 64 Linux handovers a fresh client got a reply from the replacement.
In half the runs **both clients already waiting for it lost their connections**.

The [runner](run.py) gives A one slot. A grants a POST with 100 Continue.
One GET queues before A stops. A finishes the POST and exits. A second GET
queues while no worker is running. The primary supervisor verifies that
two connections are waiting, then exits without cleanup. No client retries.

| What the client saw | Standby kept the listener | Last copy closed, same address rebound |
| --- | ---: | ---: |
| A finished the POST | 32/32 | 32/32 |
| B answered the first GET on its original connection | 32/32 | 0/32 |
| B answered the second GET on its original connection | 32/32 | 0/32 |
| B answered a fresh GET | 32/32 | 32/32 |

The control waits for both resets before rebinding. The runner checks
listener identity by inode, reads queue depth with Linux TCP_INFO and checks
each response separately. A standby here is a test process that can pass
the listening socket to B. The [TLA+ model](../../../../tla/activation_loss)
also checks what happens if it never passes that socket on.

## Reproduce

Use Linux and the [project toolchains](../../../../docs/guide.md#toolchains).
Run from the repository root. Choose a new output file for each run.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :activation)
python -B tests/library/activation/failover/run.py --rattle src/rattle/bazel-bin/activation --out ../scratch/handoffs.jsonl
python -B tla/activation_loss/check.py
```

For a C# smoke test use `--only csharp` in place of `--rattle PATH`.
The [capture](results.jsonl) starts with the kernel, architecture, round
count and binary hashes. Each of the 16 ordered pairs of C#, Blood and
buffered or streaming native Rattle ran both schedules twice, with the
order reversed on the second pass. The Rattle executable matched its
saved native verdict. This is a controlled restart on loopback. A crash
during an active request, overload and recovery time remain open.

## What survives a full queue and a supervisor exit during a POST?

**The listening socket determines the fate of the waiting GETs.** The
accepted POST already belongs to A. In the [32 recorded handovers](pressure.jsonl)
A completed all 32 uploads and B answered every fresh probe. A fresh
probe alone would have missed 32 lost connections.

| Listener used by B | A completed POST | B replied on original GET sockets | Original GETs reset | B replied to fresh GET |
|---|---:|---:|---:|---:|
| Standby kept the listener | 16/16 | 32/32 | 0/32 | 16/16 |
| Last copy closed, address rebound | 16/16 | 0/32 | 32/32 | 16/16 |

We ran [3e615d49](https://github.com/davidfowl/wirelab/tree/3e615d49)
to [b7f7df0b](https://github.com/davidfowl/wirelab/tree/b7f7df0b) and the
reverse. Each direction used two fresh launches per recovery mode for
C#, Blood, native Rattle buffered and native Rattle streaming. Each pair
used the same adapter in A and B. The second round reversed the order of
the recovery modes.

```mermaid
sequenceDiagram
    participant U as Upload client
    participant A as Worker A
    participant S as Primary
    participant Q as Listen queue
    participant B as Replacement B
    U->>A: POST with Expect
    A-->>U: 100 Continue
    Note over Q: Two GETs queued, extra connect pending
    S->>A: Stop accepting
    A-->>S: Draining
    Note over S: Primary exits without cleanup
    U->>A: abc
    A-->>U: 200 Aabc and EOF
    Note over A: Drained and exited
    alt Standby holds a copy
        Q->>B: Same two GET sockets
    else Last copy closed
        Note over Q: Both clients see reset before rebind
    end
    Note over B: A fresh GET succeeds in both cases
```

### Which events did we actually observe?

1. The [driver](pressure.py) occupies A's only slot. On Linux 6.18.64
   x86-64, TCP_INFO reported a configured backlog of one and two queued
   connections. A further nonblocking connect stayed in SYN_SENT for the
   100 ms observation window. The client abandoned it before stop. Other
   kernels may enforce a different capacity.
2. The primary controls A over pipes. It checks the full queue before
   requesting stop and again after A acknowledges drain. It exits with
   status 73 without cleanup. The test parent reaps both processes and
   keeps a listener descriptor only in the standby case.
3. Only after observing the primary's exit and checking A is still alive
   does the driver send the three promised bytes. It checks A's reply,
   EOF and successful exit before starting B. With standby it also checks
   the original listener inode and both queue entries. The control waits
   for both resets before rebinding the address.
4. Each original GET has its own socket. No request is retried. The driver
   checks each response's status, framing, body and EOF. After B drains,
   the parent checks it can still accept another connection.

The [TLA+ model](../../../../tla/activation_loss/pressure/) considers both
orders of releasing A's and the primary's descriptors. It assumes the
queue capacity and last-close behavior we checked separately on Linux.
No trace proves exactly-once handler dispatch. These are development
builds. A supervisor loss before the drain acknowledgement, loss of A,
sustained arrivals and recovery of the abandoned connect remain outside
these runs. The four timing fields cover the driver's wait for primary
exit, A's remaining drain, replacement startup including any resets and
rebind, and service through the fresh reply. They include scheduling
delays and do not establish a service deadline.

### Replay and rebuild

Run from the repository root on Linux with both Git revisions available.

```sh
source env.sh
python -B -m tests.library.activation.failover.report
python -B -m unittest tests.library.activation.failover.test_pressure
python -B tla/activation_loss/pressure/check.py

work=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=2
bash tests/library/activation/failover/pair.sh "$work"
python -B -m tests.library.activation.failover.pressure "$work" --out "$work/run.jsonl"
python -B -m tests.library.activation.failover.report "$work/run.jsonl"
```

The [build script](pair.sh) uses the pinned checkout of each adapter
and library. The default Rattle path builds `:activation` using Bazel.
The recording used .NET SDK 11.0.101 with runtime 11.0.1, Blood 0.0.19
and separately prepared native Rattle outputs. We replayed the audited
Bazel actions for the pinned library and adapter with the existing
compiler and unchanged dependency artifacts, checked each published
executable against its verdict and only then shared storage for duplicate
files. The earlier executable also matched the previous handover build.
To reuse those exact outputs, pass a second directory argument containing
`3e615d49/` and `b7f7df0b/` with `activation` and `activation.verdict` in
each. Both digests must match the recorded header. The runner rechecks
binary identity after the series. This does not independently verify
the compiler or the provenance of its dependencies.

The first two passes produced the same client outcomes, but the C# DLL
digests differed between temporary directories. The script now maps
the checkout root to a stable path for compilation. In a fresh build
of each revision in a second directory, `Http11.dll`, `Activation.dll`
and `Activation.runtimeconfig.json` matched byte for byte. The table and
archive use the path-mapped run. This check covers these artifacts on
one machine with the same SDK.
