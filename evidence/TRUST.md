# What does the running server still depend on?

Consider a second 100 Continue. The upload client has already released
the body once. Its decision function must never authorize another copy.
A GC defect could still invalidate a run. We can rule out a faulty decision
for every modeled input while leaving that possibility open.

## Follow one claim

1. [Rattle's grant function](../src/rattle/grant/src/lib.rt) requires a release
   to imply that the body was unsent, the status was 100 and fewer than
   16 interim replies preceded it. The limit is local policy.
2. [Native controls](native-grant.log) change the code to allow repeated
   or late release. Rattle rejects both. Removing the requirement to wait
   on a hint still permits the original implementation.
3. [Lean](../lean/GrantBridge.lean) relates the translated clauses to a
   model of the C# Release decision and a finite driver trace. It checks
   that the weakened clauses allow two decisions on 103. [Results](grant-bridge.log).
4. [Blood grant verification](BLOOD-GRANT.md) checks the emitted quota callee and the six decisions against the C# model and Rattle clauses.
5. [Socket tests](../tests/models/continue_model_checks.py) check the actual body on
   small exchanges. They can detect mistakes outside the pure decision.
   They cannot establish correct operation under every scheduler or runtime.

## What crosses the boundary

| Evidence | What remains assumed |
|---|---|
| C# selected compiled IL with a restricted Lean interpreter | Correct extraction, interpretation and linkage. Applying the theorem to actual runs additionally relies on the .NET 11 JIT, GC, runtime and the behavior of the library calls the server uses. The IL check bypasses reliance on C# source semantics for those specific bytes. |
| [Blood emitted LLVM](BLOOD-IR.md) for line, coding and framing decisions | The templates and extraction reflect the instructions, with the assumed inputs and ABI. Optimization, linking, runtime and callers still matter. [The grant check](BLOOD-GRANT.md) adds two more functions under the same assumptions. |
| [Rattle native contracts](NATIVE.md) and verified backend | Frontend lowering to MIR, AnTT, library contracts, driver, bootstrap, build chain and correspondence of the x86/Linux model to the host. Runtime resource exhaustion can still abort a program. |
| [Vigil](../vigil/README.md) scenarios | That the model matches the server it describes, which nothing checks except marks recorded from a build. The schedules, lags, delays and sizes each scenario lists, and for a sampled one its seeds. The checker itself: one implementation in Blood, compared once with a discarded prototype on seven models, and its state reduction compared with the unreduced search on the explored scenarios. |
| [TLC](../tla/README.md) interleavings | Bounds, modeled actions, scheduling assumptions and the projection to concrete tests. A checked trace model does not establish that a socket implementation refines it. |

All of these depend on choosing a sufficient specification. They also
share a risk of correlated mistakes in the translation and tests.
A counterexample is often easier to audit than the absence of one.

For the exact toolchain assumptions read the
[Rattle threat model at the checkout used here](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md).
Its verified backend source and the executable used for compilation
are different claims. The trust list includes the bootstrap and the
build's caches. The upstream project warns against deployment.
A verified executable's guarantee concerns its stated contract. Our
network entry point does not specify the entire HTTP conversation.

The same upstream document lists known problems with stale proof caches,
contracts that can mislead a reader and frontend miscompilations. A
matching binary hash cannot establish that the lowered program matches
the source author's intent. This is why the project checks the
[application build plan](check-rattle-plan.py), changes contracts and
implementations separately, and replays actual socket exchanges.
