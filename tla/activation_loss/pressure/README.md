# Can A still answer after the primary exits?

A has sent 100 Continue on its only slot. Two GETs fill the listener's
queue. A third connect waits outside it. A receives the drain signal and
the primary exits **before the client supplies the POST body**.

[QueueLoss](QueueLoss.tla) reuses [ActivationLoss](../ActivationLoss.tla).
The two original clients keep their names `early` and `gap`, but now both
queue before stop. A can release its listening socket before or after the
primary exits. Its accepted socket stays independent. After A replies
and exits, B either inherits the listener from standby or binds anew.

| Last original copy | POST | Original GETs | Fresh GET | TLC states generated / distinct |
| --- | --- | --- | --- | ---: |
| Standby retains it | A replies | B replies twice | B replies | 66 / 43 |
| Closed | A replies | Both reset | B replies | 108 / 53 |

Run from the repository root with the pinned TLC 2.19 jar.

```sh
source env.sh
TLC_JAR=/path/to/tla2tools.jar python -B tla/activation_loss/pressure/check.py
```

Both searches check capacity, ordering, one active GET at a time,
terminal outcomes, eventual fresh reply and absence of nonterminal
deadlock. The [runner](check.py) requires two failures. Admitting the
extra connection breaks capacity with both originals still queued.
Disabling transfer deadlocks after A replies with both originals still
waiting on the standby's listener.

The queue bound is two observed places, not a general formula for Linux
backlog. The driver observes a pending third connect and abandons it before
stop. The model also allows abandonment during drain, always before B.
It assumes the client never retries, last close loses both queued GETs,
rebinding succeeds after both resets, and the fresh probe waits for both
original outcomes. Weak fairness of `Workload` excludes indefinite
stuttering in this finite scenario. There are no elapsed time bounds.
TLC does not verify TCP state transitions or the adapter's descriptor
handling.
