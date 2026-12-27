# Which Date does a racing writer copy?

The [local Date rule](../../../../../spec/DATE.md) requires UTC at
origination and IMF-fixdate (RFC 9110 §§6.6.1 and 5.6.7). For the
[private comparison](../), require the same 29 bytes as formatting the
one UTC sample taken by this call to `Start`. A clock can go backwards.
An older publication can replace a newer one.

[The builder](../build.py) inserts [CopyDate](../Stamp.cs.in#L18-L29)
and uses [the existing call site](../../../../dotnet/date/run.py#L15-L19).

| Step in [Stamp.tla](Stamp.tla) | C# decision |
| --- | --- |
| Sample | Pass `DateTime.UtcNow` once. Divide its ticks by 10,000,000. |
| Read | Read one reference with `Volatile.Read`. Reuse only a non-null snapshot whose second equals the sample's second. |
| Publish | On a miss construct a [private stamp](../Stamp.cs.in#L1-L14) and publish that reference with `Volatile.Write`. |
| Copy | Copy the local stamp even if the shared reference has changed. |

[Fresh.lean](Fresh.lean) proves `fresh` for any natural tick count and
any observed empty or coherent slot. The selected key and bytes equal
those for the sampled second. `publication` preserves coherence when
another valid value intervenes between reading and publishing. A hit
leaves the intervening value in place. Neither result needs an ordering
of clock samples or a read of the latest publication.

TLC 2.19 explored 117 distinct states (218 generated) for two writers
making one call each. Each samples second 1 or 2 independently. The slot
starts empty or with second 2. Two distinct tokens stand for formatted
bytes. TLC checked every completed copy against its sample and checked
that both calls finish under weak fairness of the combined step. The
calls are finite and each step advances one writer. Freshness itself
does not rely on fairness.

| Control from the builder | Counterexample to freshness |
| --- | --- |
| `reread`, start empty | One writer publishes, the other publishes a different second, then the first writer copies the second writer's bytes. |
| `rollback`, start with second 2 | A writer samples second 1. Accepting a key greater than or equal to the sample reuses second 2. No new stamp is published. |

Run from the repository root with Lean 4 and the pinned TLC jar.
The check requires both counterexamples and verifies their publication counts.

```sh
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m bench.scale.kestrel.dated.model.check
```

The model assumes atomic reference publication and visibility of fully
constructed stamps after an acquiring read. Construction is private
until publication. The array must never be mutated or exposed, and
each destination must be owned by its writer. Under these assumptions
a publication and a local copy can each be modeled as one step.
The formatter must succeed and produce the same 29 bytes for all UTC
samples in a second. The checks do not verify the formatter, runtime
memory model, compiled writer, wire delivery, allocation or CPU cost.
