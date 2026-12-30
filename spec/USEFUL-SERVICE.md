[Overload policy](OVERLOAD.md) / [Resource gate #4](https://github.com/davidfowl/wirelab/issues/4)

# When must a turn produce useful work?

A fair queue can give every client a turn and still deliver nothing
except 503s. That [happened in the first experiment](../bench/overload/).
The application below has a narrower obligation. **A valid, eligible GET
with sufficient time to finish must receive the intended response even
if CPU never cools.** Count a success only after checking the complete body.
A refusal, a missed offer and a fast error each earn zero credit.

This is a local design for a [bounded GET application](../bench/overload/service/).
It leaves the shared libraries and their default admission policy unchanged.

## Which resource is scarce?

At the listener, apply the fixed rules for the backlog, connection slots,
head and body sizes, endpoint concurrency, deadlines and shutdown. No sample
can override those limits. No extra task or timer waits outside admission.
Before HTTP admission an excess connection may remain in the backlog or fail.
A client in the backlog has no promise of receiving an HTTP reply.

Apply the [three-state transition](OVERLOAD.md#what-drives-the-mode)
separately to CPU and memory. Use one sampling task per process. The
experiment uses 600, 800 and 950 thousandths, three cool intervals and a
600 ms lifetime. Losing either counter restores fixed operation for future
decisions. The sampler sends a missing observation after a gap. Expiry also
works when the sampler stops entirely.

| Decision point | Open | Drain threshold reached | Refuse threshold reached |
|---|---|---|---|
| Memory at HTTP admission | Fixed rules | Finish the admitted HTTP response and announce closure | Refuse new work before callback or Continue |
| CPU at entry to an admitted GET callback | Run immediately | Wait 2 ms before work | Wait 8 ms before work |

Each row uses its **latched mode**, including hysteresis. A memory refusal
wins even on an idle CPU. All work can be refused when hard capacity is
exhausted, the listener is stopping, or memory remains in Refuse. A grant
already issued to an uploader remains in force. CPU alone never demands
that a client discard a reusable connection in this application.

The two reads can straddle a publication. For example, after HTTP admission
a memory spike can refuse the next request while the first still starts
work. Do not reinterpret the first admission when reading CPU. No new
reading can restart a timer or postpone the same GET again. A wait does not
extend any enclosing deadline. Cancellation and shutdown may interrupt it.

## What bounds the queue?

There are eight connection slots. Each can hold at most one current exchange,
so at most eight callbacks can be waiting. A waiting callback keeps its slot
and yields the executing thread. It checks elapsed monotonic time before
running the work. A late timer adds delay. The programmed delay bounds
neither scheduling lag nor total latency.

For a general listener with S slots and a continuous 8 ms delay, each fully
contained wait consumes at least 8 ms from one slot. Over T milliseconds
the slots together can cover at most S × T milliseconds of waits. With eight
slots this permits at most 1,000 completed waits wholly inside one second.
Up to eight waits may already be in progress at the start. This limit
applies only while the long delay persists. **It does not cap CPU.**
A 1 ms handler and a 10 ms handler have different CPU costs at the same rate.

## What does the guarantee assume?

* A connection is selected under the [existing fairness assumptions](CONNECTIONS.md#what-waits-when-the-listener-is-full).
  A queued peer has a finite number of predecessors, releases continue
  and acceptance is scheduled. The eight-slot example only promises a
  chance to a ninth client after an owner can release a slot.
* The head is valid, a hard permit is available, the route exists and memory
  permits admission. There is capacity to run at least one handler and
  deliver its response. A willing client stays connected and reads.
* Bound dispatch, including any reconnect and queue time, by D. Bound timer
  and scheduling overshoot by L, successful handler work by W and delivery
  through verification by R. For deadline B, require
  **D + 8 ms + L + W + R < B**. No cancellation, shutdown or clock fault
  occurs. An assumed bound must be supported separately on a deployment.

[Lean](../lean/Service.lean) proves admission and the nominal delay bound.
`slotProgress` proves that every eligible turn in any finite prefix finishes
within the stated budget under these assumptions. `contrast` shows why a
policy refusing every hot turn fails even with zero other overhead.
`hotCapacity` gives the aggregate bound assuming serial waits on each slot.
The proof takes mode snapshots as input. It does not establish OS fairness,
telemetry accuracy or a bound on scheduling delays.

[The Vigil schedule](vigil/service.vigil) sends eight GETs before reading the
first response, checks a full recovery sequence inside one sample lifetime
and changes memory pressure while an upload has a grant. The [recording](vigil/traces/service.trace)
ties that schedule to the .NET 11 host. A reply in less than the requested
wait falsifies the delay rule. A longer observation alone cannot prove
the handler actually waited. The driver also checks callback counters.

## What settles the release decision?

Require useful replies from every active lane when eligibility holds.
Keep both the [full client clock and the service upper bound](../tests/server/admission/handover/window/).
A prompt refusal fails the useful-service requirement. Report unsent offers,
outages and latency alongside CPU and memory. A reduction in CPU that comes
from serving less traffic is a capacity tradeoff.

Keep fixed admission unless an identified deployment needs less CPU and a
candidate meets its hard limits, minimum useful rate, latency and recovery
requirements on the relevant artifacts. A comparison on this GET host does
not qualify arbitrary application handlers or other listeners.
