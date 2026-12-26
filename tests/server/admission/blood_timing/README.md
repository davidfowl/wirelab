[Connection policy](../../../../spec/CONNECTIONS.md) / [#194](https://github.com/davidfowl/wirelab/issues/194)

# Can two clients read replies from the same slot?

Yes. The first reply can sit unread on the client after the server has reused the slot. Here is what [worker 3](observations/delayed.log) did on a private copy of the eight-worker Blood store. Seven other clients held their slots throughout the change.

| Worker time from first replacement's idle stamp | Event |
|---:|---|
| −0.180 ms | Starts releasing the first writer, peer 35944 |
| −0.100 ms | Enters the first replacement, 35964 |
| 0 | Begins waiting for another request |
| 100.216 ms | Selects this slot |
| 100.242 ms | Final receive found no input. Worker chooses retirement. |
| 100.259 ms | Starts releasing 35964 |
| 100.325 ms | Enters the second replacement, 35966 |

The [client](observations/delayed.json) observed the two sockets become readable **101.416 ms apart**. It left the first reply unread until the second was ready. Both bodies verified. The first ended at EOF. The second handled another GET. A late observer saw two readable sockets after releasing only one writer.

This reproduces the symptom in [#191](../blood_recheck/integration.md). There were no worker samples on that failure. Its cause remains unknown. The [portable test](../../../../conformance/run.py) still requires one readable socket after each release.

## What distinguishes an extra admission?

[The driver](live.py) reuses the portable pressure queue. Six peers each hold a partial request. Two stalled writers occupy the last slots. Two more peers queue GETs. We follow the failing order with writer 1 resuming first and writer 2 set to disconnect. The [Rattle comparison](../rattle_timing.py) releases the other writer first.

| Schedule | Observation |
|---|---|
| [Prompt](observations/immediate.json) | The observer immediately reuses each replacement. Both writers release separately. No worker retires. |
| [Delayed](observations/delayed.json) | Only writer 1 releases before both queued replies are visible. The first replacement retires as shown above. |
| [Nine-worker control](observations/extra.json) | With neither writer released, a ninth peer got a valid reply. Replay requires all eight original owners present when the ninth read occurs. |

The [idle example](observations/idle.json) uses seven peers that sent a request prefix. The eighth client sent its second request and established that a reply was waiting. It deferred reading that reply until the waiter had finished. Its worker retired after 101.602 ms idle. The waiter completed in 128.630 ms. The next attempt on the old connection failed. [Changing the floor to 10 ms](observations/early.json) allowed retirement after 10.150 ms. Replay requires the control to violate the original 100 ms rule at both selection and retirement.

## What do the timestamps mean?

[The probe](probe.py) copies the example's peer-address provider into the private store and records monotonic nanoseconds, worker index, event and value. The accept sample includes the client port. A read or buffered event records the available byte count at the start of a request. Selection and retirement include the idle stamp. An enter sample follows slot acquisition and a leave sample precedes release. These intervals give a **lower bound** on simultaneous ownership. Instrumentation adds work and can change scheduling.

[Replay](replay.py) joins the two logs by loopback peer port. It never subtracts a worker timestamp from a client timestamp. It requires unique peers in each capture and orders the events on each worker across successive clients. The live driver checks status, payloads and EOF. Saved event records cannot recheck those bytes. A recorded read demonstrates input was available at the worker. It does not identify when a byte arrived in the kernel.

Agent `observer_review` built the probes and captured these schedules against [04fe970](https://github.com/davidfowl/wirelab/commit/04fe970). The two observer schedules used the same store binary. Reviewer `batch_review` reproduced the offline results and changed the log to select after 10 ms while still retiring after 100 ms. That escaped a retirement-only check. [Tests](test_replay.py) also cover an invented worker ID, a clock reversal between peers, a stale idle stamp and an extra release.

## Reproduce

From a full checkout with the pinned Blood toolchain. The first two commands after setup need only Python. The last builds four private copies and uses the shared lock on port 18198. Choose a new output directory each time. Keep a failed capture for diagnosis.

```sh
source env.sh
pkg=tests.server.admission.blood_timing
python -m "$pkg.replay"
python -m unittest "$pkg.test_replay"
python -m "$pkg.run" "$(mktemp -d)/observations"
```
