# What must be true at each probe?

[LiveBuffer.tla](LiveBuffer.tla) models one successful wave of the
[driver](../capture.py) with eight fixed uploads, twenty independent
GETs and a separate probe connection. The driver withholds the last
byte of each upload until the first probe returns.

| Count | Corresponding events |
| --- | --- |
| Charged | One 4 MiB [reservation](https://github.com/davidfowl/wirelab/blob/5d74852f/src/rattle/src/lib.rs#L1122-L1141) per grant, through [output](https://github.com/davidfowl/wirelab/blob/5d74852f/src/rattle/src/lib.rs#L1284-L1291) until refund. |
| Paused | The [probe patch](../probe.patch) counts a collector after it copies 4 MiB minus one byte and until its next read returns. |
| Live | A vector from that counted prefix through the [checksum handler](https://github.com/davidfowl/wirelab/blob/5d74852f/src/rattle/checks/soak.rs#L24-L35). Earlier partial allocations are outside this count. |

At the first probe all three counts must be eight. Once all eight
successor GETs have completed, all three must be zero. The separate
credit check precedes the second probe. Neither probe measures how
many pages the allocator can return.

From the repository root with `TLC_JAR` set to the pinned TLC 2.19 jar, run

```sh
python -B bench/soak/rattle/worker_recovery/live_buffer/model/check.py
```

TLC generated 4,065 states and visited 1,362 distinct states. The runner
also requires four counterexamples.

* All credit can be charged and twenty GETs completed before any
  collector counts its prefix if the driver skips the pause check.
* Sending a tail while the probe runs violates the ordering even
  before the server reads it.
* A probe waiting for all final reads deadlocks with clients waiting
  for the probe reply.
* All paused counters can clear before even one checksum completes
  or any credit returns.

Each step advances one anonymous participant or the driver. Weak fairness
of these finite steps excludes permanent stuttering. The model assumes
successful reads, writes and scheduling, without deadlines or other users
of the budget. It counts completed response writes and omits network
delivery delays. The driver checks each checksum and socket identity.
The model covers neither of those checks, individual atomic loads,
allocator behavior nor latency.
