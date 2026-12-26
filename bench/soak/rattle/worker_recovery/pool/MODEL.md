# What if three callbacks return buffers together?

One listener has two idle slots. Three callers already hold a full
grant each. [TLC](Vectors.tla) interleaves each caller's first positive
slice, callback or early exit, and output completion. A first slice
takes an idle vector when possible. A short body or aborted read
discards its vector. A callback with a full, exact-capacity body may
return the cleared vector while the response still holds credit.

From the repository root with the pinned Lean and TLC tools, run

```sh
source env.sh
lean -DwarningAsError=true bench/soak/rattle/worker_recovery/pool/Pool.lean
python -B -m bench.soak.rattle.worker_recovery.pool.model
```

| Rule or controlled change | TLC result |
| --- | --- |
| Cap, storage, credit, deadlock and eventual recovery | Passed, 520 states generated, 152 distinct |
| Remove the two-slot cap | Cap fails, 138 distinct states reached |
| Refund when parking a vector | Credit fails, 8 distinct states reached |
| Remove weak fairness | Recovery fails by stuttering, 152 distinct states reached |

The [runner](model.py) checks the uncapped counterexample's idle counts.
They start at zero, stay zero for three checkouts and rise to 1, 2, 3.
The [loopback schedule](routes.py) holds back the final byte on all
three uploads. It expects 1, 2, **2** idle vectors after successive
replies and zero reuse hits during that wave. A hit would mean a later
checkout took a returned vector. The model permits all three returns
before any output finishes. The probe waits for a marker after each
reply, so it observes a different output order with the same pool events.

TLC counts one credit unit per grant. Only terminal output or cleanup
can release that credit. Reading plus idle vectors cannot exceed three.
Each caller has finitely many steps. Recovery assumes weak fairness of
each caller's advance, including eventual completion or cancellation of
I/O. The terminal state permits stuttering. There are no new arrivals,
clock bounds or assertions about scheduler fairness in a real process.

[Lean](Pool.lean) proves the count bounds for arbitrary finite model
traces from empty. It also constructs a state with a returned vector
and its credit still charged. Both models assume atomic pool operations
and successful allocation. Neither checks lock implementation, retained
allocator pages, resident memory or refinement of the [native patch](pool.patch).
