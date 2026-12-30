# Who owns the five connection slots?

The [C#](Program.cs), [Blood](blood/main.blood) and [native Rattle](../../../../src/rattle/examples/connection_budget.rs) probes each start two TCP listeners and one hosted connection against a shared [connection budget](../../../../spec/CONNECTIONS.md#what-if-two-generations-need-the-same-connection-slots). Both listeners serve a GET. The first handler waits for the host to release it. This makes the overlap observable without relying on sleep durations.

| Event | Free | What the host can observe |
|---|---:|---|
| Start A, then B | 3 → 1 | Each listener reserves two slots, even with only one peer. |
| Admit a hosted peer | 0 | The last slot is usable. |
| Try a second peer | 0 | All three refuse before HTTP service. |
| Start draining A | 0 | Its handler is still running. |
| End the hosted call | 1 | Exactly one slot returns. |
| Try a third listener | 1 | The host can still accept the queued peer itself. |
| Stop B, then let A finish | 3 → 5 | Each listener returns two slots. |
| Bind an occupied port | 5 | The failed startup returns the full charge. |

The three recordings on Linux x86-64 include the binary hashes. Ticks order observations. They measure neither latency nor fairness.

* [C# on .NET 11.0.1](../../../../spec/vigil/traces/connection_budget.trace) borrows the stream. Refusal leaves it untouched and open. The host cancels an outstanding read. A separate EOF check verifies that normal return also preserves ownership.
* [Blood 0.0.19](../../../../spec/vigil/traces/connection_budget_blood.trace) takes the descriptor. Refusal closes the moved peer without sending a response. The [driver](blood/drive.py) closes the active client after a 204 to end the hosted read. The same `cancelled` mark records the slot returning. For the listener shortfall, the driver retains the original listening socket and accepts the queued peer after Blood declines the inherited copy. One worker serves each two-slot pool.
* [Native Rattle](../../../../spec/vigil/traces/connection_budget_rattle.trace) uses two inherited TCP listeners with one worker per pool. Its hosted test transport waits for a signal before returning EOF. The refused transport fails on any I/O. Both check that no credit has returned during teardown. The host accepts a waiting peer after Rattle returns `WouldBlock` for the inherited copy. The probe retains both shutdown handles through the final balance check.

The recorded Rattle run rebuilt the library and probe with cached
dependencies and the native compiler whose SHA-256 starts with
`f33002fbf311d44a`. It reused the Bazel action commands for the library
and the `hello` example with the probe name and source substituted. The
[trace](../../../../spec/vigil/traces/connection_budget_rattle.trace)
identifies the executable and verdict. The altered binary
`1c0b7668d7b0b97d` failed at `first(4)`. This local check leaves clean
release builds and concurrent calls to the ordinary listener untested.

## Repeat from the repository root

With the repository toolchains installed, build Vigil once with `vigil/check.sh`. Then run

```sh
lean -DwarningAsError=true lean/ConnectionBudget.lean
python -B tests/server/admission/connection_budget/check.py --controls
bash spec/vigil/check.sh
```

Use `--server blood`, `--server csharp` or `--server rattle` with `--trace PATH` to save one judged recording. Blood and Rattle run in private Linux network namespaces. The Rattle driver checks that each executable has a separate matching verdict. The control builds a separate copy charging one slot for a two-slot listener. It must fail at the first count with four slots free instead of three. A build failure or a timeout never counts as detection.

[Lean](../../../../lean/ConnectionBudget.lean) assumes atomic steps and checks the capacity bound for arbitrary histories. [Vigil](../../../../spec/vigil/connection_budget.vigil) checks this schedule and catches early release, partial admission, missing rollback and reading after refusal. The [replay tests](../../../../spec/vigil/check.py) change three balances and swap two equal observations. The native checks exercise a single ordering. They do not verify the runtimes, prove the atomic instructions correct or bound memory held by application code.
