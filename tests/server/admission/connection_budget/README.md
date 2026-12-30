# Who owns the five connection slots?

[Two TCP listeners and one hosted stream](Program.cs) exercise the public .NET 11 API against a shared [connection budget](../../../../spec/CONNECTIONS.md#what-if-two-generations-need-the-same-connection-slots). Both listeners serve a GET. The first handler waits for the host to release it. This makes the overlap observable without relying on sleep durations.

| Event | Free | What the host can observe |
|---|---:|---|
| Start A, then B | 3 → 1 | Each listener reserves two slots, even with only one peer. |
| Start a hosted read | 0 | The last slot is usable. |
| Try a second stream | 0 | Refusal leaves the stream untouched and open. |
| Start draining A | 0 | Its handler is still running. |
| Cancel the hosted read | 1 | Its one slot returns. The host still owns the stream. |
| Try a third listener | 1 | The host can still accept the queued peer itself. |
| Stop B, then let A finish | 3 → 5 | Each listener returns two slots. |
| Bind an occupied port | 5 | The failed startup returns the full charge. |

The probe also checks that ordinary hosted EOF returns capacity and leaves the stream open. [The recording](../../../../spec/vigil/traces/connection_budget.trace) includes the hashes of the .NET 11.0.1 assemblies run on Linux x86-64. Ticks order observations. They measure neither latency nor fairness.

## Repeat from the repository root

With the repository toolchains installed, build Vigil once with `vigil/check.sh`. Then run

```sh
lean -DwarningAsError=true lean/ConnectionBudget.lean
python -B tests/server/admission/connection_budget/check.py --controls
bash spec/vigil/check.sh
```

Pass `--trace PATH` to save a new judged recording. The control builds a separate copy charging one slot for a two-slot listener. It must fail at the first count with four slots free instead of three. A build failure or a timeout never counts as detection.

[Lean](../../../../lean/ConnectionBudget.lean) assumes atomic steps and checks the capacity bound for arbitrary histories. [Vigil](../../../../spec/vigil/connection_budget.vigil) checks this schedule and catches early release, partial admission, missing rollback and reading after refusal. The [replay tests](../../../../spec/vigil/check.py) change three balances and swap two equal observations. The native checks exercise a single ordering. They do not verify the .NET runtime or bound memory held by application code.
