[Activation](../../spec/ACTIVATION.md) / [Supervisor loss](https://github.com/davidfowl/wirelab/issues/199)

# Can a healthy replacement lose both waiting clients?

Yes. A fresh GET reaches B in both recovery modes. Only the original
listening socket carries the two queued connections through the outage.
The [original model](../Activation.tla) assumes a surviving supervisor.
[ActivationLoss](ActivationLoss.tla) drops that assumption after A drains.
[Loss during drain with a full queue](pressure/) moves the exit earlier,
while A still owes the POST reply and both queue places are occupied.

| Observation | Standby keeps a copy | Rebind the same address |
|---|---|---|
| Admitted POST | A replies | A replies |
| Queued connections before B starts | 2 | 0 |
| GET queued before stop | B replies | Reset |
| GET queued after A exits | B replies | Reset |
| Fresh GET | B replies | B replies |

## Replay the distinction

From the repository root, with the project's pinned TLC jar, run

```sh
source env.sh
python -B tla/activation_loss/check.py
```

The [runner](check.py) uses `TLC_JAR` or the default `../scratch/tla2tools.jar`.
TLC 2.19 explored 30 distinct states with a standby and 19 without.
Neither run had a reachable nonterminal deadlock. Only a successful fresh
probe enables the terminal self-loop.
Both checks require at most one active GET, the expected outcome of every
client, and eventual completion of the fresh GET. The latter prevents a
stalled run from satisfying the outcome check just because it never ends.

The runner then requires two counterexamples and checks their final states.

1. Enforce `Preserved` even without a standby. A has sent 100 Continue.
   The early GET queues. Stop A, supply the POST body, complete its reply
   and release A's listener copy. A exits. The gap GET queues. The primary
   exits, closing the last copy. Both clients observe resets. Start B on a
   new socket at the same address. A fresh client gets B's reply. This
   violates `Preserved` in state 16.
2. Keep a standby copy but disable transfer to B. After the primary exits,
   both connections remain queued. No action can advance in state 9.
   Keeping the descriptor alone provides no progress guarantee.

## What the model assumes

There is one POST, one slot per generation, two original GET connections
and one fresh probe. No client retries. The model interleaves release of
A's copy with the POST body and response. B can accept either queued GET
first, and the clients can read completed replies in either order. The
fresh probe waits for both outcomes. Weak fairness of `Work` excludes
permanent stuttering while work is enabled. Every action advances this
finite scenario, so it needs no bound on elapsed time.

The [Linux check](../../tests/library/activation/failover/run.py) follows
the same schedule and checks the listener inode, queue depth via TCP_INFO,
the POST response, both original connections and a new connection. It
waits for resets before rebinding in the loss control. This ordering is a
test choice. The model assumes the last close loses both unaccepted
connections and that rebinding succeeds. TLC does not prove kernel behavior,
descriptor transfer in the adapters, or progress under overload.
