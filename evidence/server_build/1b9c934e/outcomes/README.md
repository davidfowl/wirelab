[Server RC6](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10)

# Can the listener drain after an application failure?

**Yes, in all three archived adapters.** A handler returned an invalid
response. The next GET completed and the listener drained. Each library
reported one application failure, one completion and zero listener
failures. Counting the application failure against the listener would
give an operator the wrong reason to replace a healthy process.

| Adapter | Exchange schedules passed | Listener checks passed |
|---|---:|---:|
| C# on .NET 11 | 68 | 3 |
| Blood | 76 | 3 |
| Native Rattle | 159 | 3 |

The [exchange tests](../../../../tests/library/#how-did-each-exchange-end)
distinguish rejection, overload, application failure and phase timeouts.
They compare exact totals, including zeros. The 303 schedules include
29 C# checks with a controlled clock. Rattle ran 85 streaming and 74
buffered schedules. Only the buffered Rattle host can exhaust its body
reservation. Counts describe the cases each adapter runs, not a common
coverage score. The separate prompt-report timing probes on Blood and
Rattle use the best of five observations and contribute no schedules
to these totals.

## What can we replay?

The [trace](rc6.trace) preserves three listener observations per language.
The first three numbers count drains, expired grace periods and failures.
The last counts the relevant exchange outcome.

| Observation | Listener counts | Request count |
|---|---|---|
| Port occupied at startup | 0, 0, 1 | No request |
| Invalid response, next GET and shutdown | 1, 0, 0 | One application failure |
| Handler held past grace | 0, 1, 0 | One cancellation |

[Vigil](../../../../spec/vigil/native_listeners.vigil) accepted all nine
marks. The three mutants missed the startup failure, charged the handler
failure to the listener or counted expiry twice. Each failed its expected
rule. The ticks order observations. They say nothing about elapsed time.
Replaying the marks cannot reconstruct the exchange tests.

On 31 December 2026 the [archive runner](../../#how-can-i-check-the-outcome-counters)
ran once on private Linux x86-64 loopback with CPUs 0 and 1 and .NET 11.0.1.
It verified both roots in each [archive](../archives.csv), ran the first
root and rechecked its files. The trace identifies the candidate, runner
and three ZIPs. No server was rebuilt.

## What would the operator see under load?

The [C#](../../../../bench/soak/csharp/Program.cs),
[Blood](../../../../bench/soak/blood/main.blood) and
[Rattle](../../../../src/rattle/checks/soak.rs) load applications report
available body credit and clean shutdown. None exports the exchange totals.
A 503 in the nginx log alone cannot establish which counter the library
incremented. Keep #10 open. A future load host needs to export aggregate
outcomes without request content. Compare them with admitted exchanges
and keep refusals made entirely by nginx separate.
