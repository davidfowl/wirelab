[Connections](CONNECTIONS.md) / [Resource limits](https://github.com/davidfowl/wirelab/issues/4)

# When should an HTTP server shed work?

**Opt-in policy.** [C#](../src/csharp/README.md#how-can-the-host-shed-work),
[Blood](../src/blood/README.md#sharing-a-pressure-reading) and
[Rattle](../src/rattle/README.md#shedding-work-under-pressure)
can apply this to running listeners and host-supplied connections. [RC2](../evidence/server_build/75667cb5/) and all
default configurations retain fixed limits. No thresholds here are
production defaults.

A request already has permission to upload. Memory pressure then rises.
May we take its reservation away to serve another request? **No.**
The change applies at the next admission. For example, with two permits
and two running handlers, even a return to normal pressure cannot give
a third handler a permit.

## Which decision can change?

| Mode when a valid head is admitted | What the server owes the client |
|---|---|
| Open | Apply all existing limits. Keep-alive is possible. |
| Drain | Apply the same limits. For an ordinary HTTP response announce `Connection: close`, finish the response and close. |
| Refuse | Decline new application work with a final 503 and close. Do not grant `100 Continue`, reserve the body or call the handler. |

These are local choices. [RFC 9110 §15.6.4](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.4)
allows a server to indicate temporary overload. Omit `Retry-After` unless
there is a basis for that estimate. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
describes connection teardown. A client can still disconnect before
receiving the reply.

* **Before HTTP.** Keep the [bounded backlog and service slots](CONNECTIONS.md#what-waits-when-the-listener-is-full).
  No extra queue, work item or per-peer timer is created by a sample.
  A connection still in the backlog cannot be promised an HTTP error.
  Reclaim idle sockets under the existing eligibility and final-read rules.
  Drain reduces reuse as requests finish. It does not sweep idle sockets.
* **At a head.** Keep the existing parsing, validation, route and size
  errors. Make one pressure decision after these checks, before granting
  application or upload access. Decline new CONNECT or Upgrade handoffs
  while draining or refusing. A successful handoff already owns its transport.
* **After admission.** Latch the result for that exchange through upload,
  suspension, response writes and teardown. A later reading cannot revoke
  a grant or extend a deadline. Preserve the existing cancellation,
  shutdown, disconnect and budget-release rules. Process pipelined requests
  in order. Do not dispatch a successor following a closing response.

## What drives the mode?

One publisher per resource domain takes pairs of CPU and memory readings.
CPU is busy CPU time over the interval divided by the CPU time available
under the configured quota. Memory is current charged bytes divided by the
configured memory budget for the same domain. Name that domain and the
source of each counter in results. Do not mix whole-machine CPU with a
single process's memory and describe both as container utilization.

Normalize each ratio to integer thousandths, rounding down and saturating
at 1,000. **An actual overrun is maximum pressure.** An unavailable metric,
invalid denominator, counter reset or expired sample is a separate missing
observation. The test protocol reserves values above 1,000 for that case.

Choose `0 ≤ low < drain < refuse ≤ 1000` and a positive recovery count
`N ≤ 65535`. Reject invalid configuration before starting. Initially Open
with zero cool observations. For each fresh pair take the larger value
`p` and use the first matching row.

| Observation | Next mode | Next cool count |
|---|---|---:|
| Either metric unavailable or pair expired | Open under fixed limits | 0 |
| `p ≥ refuse` | Refuse | 0 |
| `p ≥ drain` | Drain, or stay in Refuse | 0 |
| `p > low` | Unchanged | 0 |
| Already Open, or this is the Nth consecutive cool sample | Open | 0 |
| Otherwise | Unchanged | Previous + 1 |

Advance once per distinct sampling interval, never once per request.
Publish a coherent snapshot including monotonic expiry. Repeated reads do
not earn recovery. A reader past expiry uses fixed limits even if the
publisher has stopped. The publisher must discard any old streak after a
gap. Fixed permits must still be acquired atomically. Missing telemetry
can increase load during real pressure, so measure that failure mode too.

### Why wait for several samples?

In the [test sequence](../tests/server/overload/) the thresholds are
600, 800 and 950, with three consecutive cool intervals required.

| Higher reading | 800 | 950 | 800 | 600 | 600 | 601 | 600 | 600 | 600 |
|---|---|---|---|---|---|---|---|---|---|
| Mode | Drain | Refuse | Refuse | Refuse | Refuse | Refuse | Refuse | Refuse | Open |
| Cool count | 0 | 0 | 0 | 1 | 2 | 0 | 1 | 2 | 0 |

A single dip cannot reopen the server. Alternating high and low readings
can keep it restricted indefinitely. A fair accept queue gives an eligible
peer a turn under the [existing assumptions](CONNECTIONS.md#what-waits-when-the-listener-is-full).
A turn can end in refusal. Successful admission also requires capacity
and a sufficiently long recovery. No individual retry is guaranteed.

[Envoy's overload manager](https://www.envoyproxy.io/docs/envoy/latest/configuration/operations/overload_manager/overload_manager)
illustrates draining keep-alives before refusing requests. Its example
thresholds depend on the measured resource. We reviewed the documentation.
We have not measured Envoy or adopted its settings.

## What did a live listener do?

In [C#](vigil/traces/overload_csharp.trace), [Blood](vigil/traces/overload_blood.trace)
and [Rattle](vigil/traces/overload_rattle.trace), a client received
`100 Continue`. The host published memory at 950. A second upload
received a final 503, and the first finished with a 200. Three GETs
after a single cool interval all received 503. After two more cool
intervals a GET received 200. At CPU 800 a pipeline of two GETs got
one closing response and EOF.

The [C# controller](../src/csharp/PressurePublisher.cs) serializes
publications. One immutable reading contains both the state and its
publication timestamp. Readers take one snapshot without a lock. Age
equal to the configured lifetime already counts as expired. Both reads
and subsequent publications check expiry, including a gap with no traffic.
The host must publish each completed interval once, promptly and in order.
No timer, callback or pressure history is stored per connection.

[The live checks](../tests/server/overload/live/) also exercise a missing
sample while a cancelled handler owns its reservation. The next request
can use a different free slot. The handler's bytes and endpoint slot stay
charged until it actually finishes.

### What if a different worker finishes the upload?

[Blood](../src/blood/application.blood) can park an upload and parse
its head again when a worker resumes it. Only the first pass through
admission reads pressure. A refusal ends the exchange. A granted upload
carries one bit saying whether to drain. A parked response already carries
the final close decision. A worker can reclaim neither the upload's byte
budget nor its endpoint slot while it waits.

One sampling task per budget publishes the mode, streak and monotonic
millisecond tick in [one atomic word](../src/blood/pressure_publisher.blood).
The lifetime is measured between truncated millisecond ticks. Readers
and the publisher both discard an expired reading. The publisher must
serialize all inputs, including reports of unavailable counters.

[Lean](../lean/Overload.lean) proves that a 64-bit nanosecond clock
converted to milliseconds and any valid streak fit their fields
(`readingFits`). Given those bounds and a valid mode, `readingRoundTrip`
proves that the 64-bit shifts and masks recover all three values.
[Native tests](../src/blood/pressure_tests.blood) check the largest
clock tick and every permitted streak. The proof assumes one intact
word and a monotonic clock. It does not verify the Blood compiler,
the atomic implementation or the sampler.

[Rattle](../src/rattle/src/lib.rs) does the same when a worker
leaves a slow upload, and [its atomic word](../src/rattle/src/admission.rs)
has the same layout. So `readingRoundTrip` describes that layout too, with
the same limits. Its publisher swaps the word only if nobody else has, so two
sampling tasks each count once. A build that forgets the stored bit answers
the slow upload without the promised close, and the driver rejects it.

## Why is feedback opt-in?

At the same trial CPU budget, [C# and Blood](../bench/overload/) served
no successful GETs during sustained adaptive load. [Native Rattle](../bench/overload/rattle/)
served 1,453 of 144,000. All three used more CPU than their fixed
counterparts in both orders. Reconnecting after a refusal costs work
that the next CPU sample includes. Even after a cool streak reopens
admission, that sample can trigger another refusal. Rattle served four
clean windows and then refused 119 of the next 120 offers.

Keep fixed admission for these servers. A proof that cool readings reopen
the listener cannot guarantee the workload will produce those readings
or sustain them. Revisit the default when a different policy or workload
demonstrates lower resource use with useful service and stable recovery
in both orders.

## What evidence is still needed?

[Lean](../lean/Overload.lean) proves the transition invariants and exact
recovery count for arbitrary valid policies. Its permit theorem assumes
serialized admission. [Vigil](vigil/overload.vigil) explores the order of
a sample and a new GET with two permits. [Executable checks](../tests/server/overload/)
compare the three decision programs. None proves the telemetry source,
synchronization, socket behavior or recovery time of a deployed server.

Before enabling a default, compare fixed and adaptive builds with identical
limits and offered traffic at normal load, saturation, sustained pressure
and recovery. Include a stalled sampler. Preserve accepted and completed
work, refusals, errors, reconnects, CPU time, memory, request throughput,
queue wait, post-vacancy service, total p99 latency and recovery time.
Retain the [#303 clocks](../tests/server/admission/handover/window/).
Count refusals separately so that fast errors cannot look like an
improvement in successful service.
