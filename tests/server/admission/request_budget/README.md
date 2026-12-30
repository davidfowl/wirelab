[Admission policy](../../../../spec/CONNECTIONS.md#what-if-a-cancelled-get-keeps-running) / [C# library](../../../../src/csharp/) / [#453](https://github.com/davidfowl/wirelab/issues/453)

# When can another application use the last request permit?

One plain GET and a separate POST endpoint share one connection slot
and one request permit. The GET handler ignores cancellation. The
[probe](Program.cs) uses the public .NET 11 library with caller-owned
test streams. It waits for each event before taking the next step.

| Event | Free connections | Free requests | What the probe checks |
|---|---:|---:|---|
| GET handler enters | 0 | 0 | Even a bodyless GET takes a request permit. |
| Host cancels and finishes | 1 | 0 | The original handler task is still pending. |
| POST asks for Continue | 1 | 0 | The only reply is 503. No body byte was read. |
| GET handler faults | 1 | 1 | The continuation observes the old task and returns its permit. |
| POST retries | 1 | 1 | The peer sees 100, sends one byte and gets 204. |

The route and plan each have a local limit of one. The retry uses the
same instances, so losing either local permit on refusal would fail it.
The probe checks the whole reply sequence before recording the final
status. Ticks in the [recording](../../../../spec/vigil/traces/request_budget.trace)
order observations. They do not measure latency.

## Reproduce

From the repository root with the pinned toolchains and Vigil built,
run the following commands. Add `--trace PATH` to the Python command to
save a new recording with assembly hashes.

```sh
source env.sh
python -B tests/server/admission/request_budget/check.py --controls
vigil/bin/vigil check spec/vigil/request_budget.vigil
vigil/bin/vigil mutants spec/vigil/request_budget.vigil
```

The [control](check.py) changes cleanup in a private copy so that it
returns the permit while the handler still runs. It must report one
free request instead of zero at cancellation. A build failure or timeout
cannot satisfy that check.

The [model](../../../../spec/vigil/request_budget.vigil) also catches a
lost refund and a premature 100. [Lean](../../../../lean/BodyBudget.lean)
assumes a serial history for each grant. Neither verifies .NET scheduling
or application memory. This test covers one ordering of hosted calls.
