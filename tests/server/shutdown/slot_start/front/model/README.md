# Why signal the next group before testing for stop?

With two slots, the first can wake just as the listener stops. If it returns
without signalling group two, the other task waits forever. The launcher
cannot join the pool. The [wave variant](../variants.py) signals first,
even on the path that never calls `AcceptAsync`.

[Wave.tla](Wave.tla) checks this part of publication. The
[original model](../../Startup.tla) covers launch failure, joining tasks
and returning ownership. Here the initial state records how many workers
reached their awaits. A partial launch must fail. A complete launch can
still fail while constructing the aggregate task.

- Number slots from 1, corresponding to `index + 1`. Each power of two
  leads a group ending before the next power. Nine slots give groups
  of 1, 2, 4 and 2.
- On success the launcher signals the first gate. Each leader signals the
  next gate before its first loop test. Other workers run independently.
- On failure the launcher rejects each gate directly. Workers can leave
  between these steps. Stop can race any step on either path.

## Replay

With Java and the pinned TLC jar, run from the repository root

```sh
python -B -m tests.server.shutdown.slot_start.front.model.check
```

TLC explored 10,195 distinct states for all sizes 1 through 9 and every
launch prefix. It found no deadlock. Every accept attempt requires a
successful publication with all workers present. Eventually every gate
gets a decision and every launched worker returns or reaches its first
accept loop test.

The [runner](check.py) requires two counterexamples through two slots.
`stopFirst` must strand worker 2 after worker 1 leaves. `ignoreFalse`
must attempt an accept despite a rejected launch.

This finite model assumes reliable single publication, working continuations
and an accurate mapping from the power-of-two groups to the C# indices.
Weak fairness of `Next` excludes permanent stuttering while work is enabled.
Each step before completion consumes finite work. The model ends at the
first loop test per worker. It cannot bound scheduler delay, predict which
request finishes first or check the compiled implementation.
