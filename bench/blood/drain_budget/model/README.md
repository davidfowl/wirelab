# Order within the held prefix

[Order.tla](Order.tla) checks the [disposable Blood edit](../build.py).
The ordering starts when `welcome` admits a report to the held group.
It does not start at the client's send, TCP arrival or poll notification.
The watch can traverse several events in reverse order.

* `Join` requires the whole due stack to be the held prefix and no
  release already granted. `Insert` swaps the incoming identity into
  each position in increasing order and pushes the last displaced
  identity. For example, joining 7 to a bottom-to-top stack of 3, 5
  produces 7, 3, 5. The next protected pop still gives 5 to a worker.
* Ordinary reports stack above that prefix. `Priority` checks the
  boundary. `Pop` takes only the top. A protected pop requires an
  abstract grant, and when more remain the publication marker must
  name the report popped. `FIFO` compares all protected pops with
  join order, independently of the swap loop.
* A worker can set the watch aside and another take it up. Abandonment
  returns everything still due without waiting for a grant. `Conserved`
  checks membership and count across the stack, dispatched reports
  and returned reports. Each identity must occur exactly once.

Run with the pinned TLC 2.19 jar from the repository root.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.drain_budget.model.model
```

TLC checked 5,760 distinct states. The runner requires four failures.
The old append dispatched 3 ahead of 5. Dropping the last displaced
entry or losing the stack at handoff broke conservation. Recording
the bottom slot instead of the pop slot broke publication. A fifth
counterexample to a deliberately negated reachability check confirms
that the second worker can abandon all nine reports together.

**Bounds and assumptions.** Seven distinct held identities, two ordinary
ones, one possible handoff, one watch owner at a time. Interleavings
occur between insertions, grants, pops and transfers. Swaps within an
insertion are private. A pop counts as dispatch, independent of worker
completion. Grant abstracts the [previous publication gate](../../drain_dispatch/model/)
and cutoff. There is no socket or time model here. Under weak fairness
of the combined step this finite workload ends by dispatch or
abandonment. No starvation, timing or native refinement proof follows.
