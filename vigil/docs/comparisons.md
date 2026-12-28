[Vigil](../README.md) / **Compared with other tools**

# Compared with other tools

## How does it compare with other verification languages?

Four standard examples from other tools are in [models/classics](../models/classics). Each gives the verdict its original gives.

| Origin | Example | In Vigil | Result |
| --- | --- | --- | --- |
| TLA+ and TLC | Die Hard water jugs | [diehard.vigil](../models/classics/diehard.vigil): `choose` as the next-state relation, `always` as the invariant | The invariant "never 4 gallons" fails. The shortest counterexample is the six-move solution. |
| Promela and SPIN | Peterson's mutual exclusion | [peterson.vigil](../models/classics/peterson.vigil): shared variables, `yield` between statements, `on when` as a guard | Holds over all interleavings. Without the turn both wait forever. With test-then-set both get in. |
| Timed automata, UPPAAL | Fischer's protocol | [fischer.vigil](../models/classics/fischer.vigil): `sleep`, a write that takes 0 to 2 ms | Safe when the pause exceeds the slowest write. Unsafe when they are equal. |
| P | Failure detector with timers | [detector.vigil](../models/classics/detector.vigil): machines, queues with delay, `within ... since` | A live node is never suspected at a 5 ms timeout. It is at 3 ms. |

| Capability | TLA+ / TLC | SPIN | UPPAAL | P | Lean 4 | Vigil |
| --- | --- | --- | --- | --- | --- | --- |
| Every interleaving at a bound | yes | yes | yes | sampled or bounded | no | yes |
| Shortest counterexample trace | yes | optional | yes | no | no | yes |
| Deadlock found without being asked | yes | yes | yes | yes | no | yes, with who waits for whom |
| Deadlines as part of the model | by hand | by hand | yes | timers, untimed | by hand | yes |
| Worst-case time reported | no | no | yes | no | no | yes |
| Scheduler lag and delivery delay as inputs | by hand | by hand | by hand | no | by hand | yes |
| Resources with one holder, checked | by hand | by hand | by hand | no | by proof | yes, on the states reached |
| Every blocking point must state a deadline or "forever" | no | no | no | no | no | yes |
| Deliberately broken variants with expected verdicts | no | no | no | no | no | yes |
| Same property over a recorded trace | no | no | no | no | no | yes |
| Proof for every input and every size | TLAPS | no | no | no | yes | **no** |
| Refinement between two specifications | yes | no | no | no | yes | **no** |
| Arbitrary temporal formulas, fairness assumptions | yes | yes | subset | yes | by hand | **no**: five fixed forms and a horizon |
| Dense time | no | no | yes | no | by hand | **no**: ticks |
| State-space reduction (partial order, symmetry) | symmetry | both | zones | no | not applicable | **no** |
| Sets, functions, quantifiers as data | yes | no | limited | yes | yes | **no**: integers, strings, tuples, tables |

So Vigil is not a superset of these tools, and this page does not claim it is. It covers the kind of question WireLab used TLC for, adds time, resources, blame and broken builds as language features, and cannot prove anything about every input or every size. The [Lean proofs](https://github.com/davidfowl/wirelab/tree/main/lean) and [TLA+ models](https://github.com/davidfowl/wirelab/tree/main/tla) keep their jobs.

## How does it compare with Rattle's proof language?

Rattle's proof language attaches a contract to a total function, and the compiler checks it for every input.

```
#[total]
pub fn remaining(limit: u64, elapsed: u64) -> u64
    ensures { limit ≤ elapsed → result ≡ 0 }
    ensures { elapsed < limit → result ≡ limit - elapsed }
```

That is [WireLab's deadline arithmetic](https://github.com/davidfowl/wirelab/blob/main/src/rattle/clock/src/lib.rt). The contract holds for all 2^128 pairs of inputs, and it is checked on the function that ships. Vigil has nothing like either of those.

What the contract cannot say is in [WireLab's own account of it](https://github.com/davidfowl/wirelab/blob/main/evidence/NATIVE.md): "A verdict alone cannot tell whether the caller supplies the right state, preserves every occurrence, or acts on the result. Socket I/O remains unconfined." Nothing in a contract mentions a second process, an order of events, or a moment in time. Those are all Vigil has.

| | Rattle contract | Vigil |
| --- | --- | --- |
| Subject | One total function | Processes, queues, pools and a clock |
| Statement | `requires` and `ensures` over arguments and result | Five answers on every wait; properties over marks and state |
| Inputs covered | All of them | The ones a scenario lists or a seed draws |
| Sizes covered | All | The ones a scenario states |
| Checked against | The source that is compiled and shipped | A model someone wrote; a real server only through marks it recorded |
| Time | A number passed in | Virtual clock, deadlines, scheduler lag, delivery delay |
| Concurrency | None | Every interleaving of a small scenario, or sampled ones of a large one |
| Who waits for whom | Not expressible | Found without being asked |
| When it fails | The build is refused, with the clause | A named violation with a timeline and where the time went |
| Deliberate mistakes | Kept outside, as changed sources that must be refused | `mutant` in the language, with the scenario expected to catch it |

The two meet at one decision. [grant.step](https://github.com/davidfowl/wirelab/blob/main/src/rattle/grant/src/lib.rt) decides whether a server may send another interim reply, with ten `ensures` clauses. [contract.vigil](../models/classics/contract.vigil) restates the function and the same ten clauses. Vigil tries 324 inputs where Rattle covers every `usize`. Remove the limit on earlier replies and Vigil reports the clause `16 ≤ seen → result ≡ 2`, as Rattle would, but only because 16 and 17 were on its list.

[continue.vigil](../models/continue.vigil) is the other half. With that decision correct for every input, a server that asks it after reading the body instead of before leaves both sides waiting. No clause of the contract is false in that run.

So they do not compete. A Rattle contract is the stronger statement about a decision. Vigil is a statement about what happens around decisions. A natural join, not built: let a Vigil process call a Rattle total function for its decisions, so the model and the server share that code and its proof.
