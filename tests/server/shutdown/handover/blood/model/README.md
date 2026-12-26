# Can a worker miss the last accept wake?

In [Blood’s listener](../../../../../../src/blood/shutdown.blood),
`next_peer` installs the accept waker before the first retirement check.
It checks again after an empty nonblocking accept. There is still a gap
between that check and entering the poller.

[Accept.tla](Accept.tla) exercises that gap. In one TLC trace the worker
observes an empty socket and rechecks retirement. The supervisor then
requests preparation, removes the descriptor under the accept mutex and
wakes the worker. The worker enters the poller **after** the wake. The
pending wake lets it retry the loop guard and return.

Move registration after the second check and TLC finds a stranded worker.
The supervisor has already visited the empty wake slot. The worker installs
its handle and goes to sleep. No further client need arrive to wake it.
The head interrupt belongs to a different wait.

## Replay

Run with Java and the pinned TLC jar from the repository root.

```sh
python -B tests/server/shutdown/handover/blood/model/check.py
```

TLC generated 2,092 states, 879 distinct, with no deadlock. No accept
can win after descriptor removal. An earlier winner can reach its worker
after `wait_prepared` returns. A second witness shows this order while
an existing client completes its head and receives a reply. Preparation
alone never interrupts that wait.

The [runner](check.py) requires both witnesses and six failing changes.
Alongside late registration, it checks sleeping again without retrying,
interrupting both waits during preparation, taking a peer after handback,
resetting the interval, and choosing timeout when both expiry and an
explicit stop are visible at the drain decision.

## Bounds

One accepting worker, one independent partial head, one handback, one
repeat and two preparation ticks. Ticks can elapse during handback.
Stop can precede preparation. Completion of both workers can end the
interval early. The model ends at drain with the workers accounted for.
The [shared handover model](../../model/) covers the replacement and
grace interval separately.

Assume atomic mutex operations, visible retirement flags, one retained
wake until poll, and a successful reply when the partial head finishes
during preparation. Weak fairness of the finite, one-way work steps
excludes indefinite stuttering. This gives no time bound. The model
omits unrelated socket readiness, I/O failures and scheduler stalls.
The [native tests](../run.py) exercise concrete schedules. We have no
refinement proof for the runtime, poller or compiled code.
