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

## Can all workers exit and still disagree?

Yes. [Fanout.tla](Fanout.tla) starts with a fixed decision and one
through eight waiting slots. A rejection covers the registered prefix
after setup or aggregate failure. Post delivers one decision at a time.
Stop can occur after any post. Each worker runs once through its first
loop test, in any order after its post. As in Wave, weak fairness of
Next rules out endless stuttering during finite work.

TLC visited 5,000 distinct states with all three invariants and progress.
The [runner](check.py) also requires the following controls.

| Change | What still passes | What detects it |
|---|---|---|
| Skip the final signal after stop | No worker reports the wrong answer | Two slots deadlock after Post, Stop, Run |
| Send false to the final worker after a successful decision | Progress, no rejected accept and no late attempt, 5,755 states | SameDecision fails after Post, Stop, Post, Run |
| Ignore stop in the first loop test | Progress, no rejected accept and consistent decisions, 5,000 states | NoLateAttempt fails with one slot after Post, Stop, Run |

At [83d8e3c](https://github.com/davidfowl/wirelab/commit/83d8e3c),
reviewer `fanout_checks` independently reproduced the original 5,000
states and the weaker false-decision run of 6,002 states. Removing the
stop guard still passed the original properties. Previously, one bit
remembered **any** attempt. The model now records the current worker's
attempt and remembers any post-stop attempt separately. That changes
the number of distinct states. The last two rows run the altered
models twice, once omitting the relevant invariant, then requiring it.

[The compiled test](../SIGNAL.md) checks decision values and counts
calls at the accept site. Its controlled context delays worker execution
until after stop. Run models the cancellation test and decision to
attempt as one action. It does not cover stop between that test and
the actual socket call, already pending accepts or arbitrary host
schedulers. The shared task delivers one decision to all awaiters.
Separate Boolean results are deliberate controls on the per-slot
experiment, not a claim that the shared task can split its result.
