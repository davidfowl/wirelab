# When did the mixed writer report become visible?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous pipe samples](../)

## Expected behavior before capture

Use the local [mixed shutdown policy](../../../../../../conformance/shutdown.py).
All three responses have 16 MiB bodies. Keep writer 1 paused. Resume
2 then 3. Require each full body, EOF and matching written line in
order, with both reads inside the original 1,000 ms grace and the
existing stop and restart checks. Preserve every portable failure.

Compare an ordinary .NET 11 host with a temporary copy recording the
actual final deadline check, task observations and control writes.
Take nonconsuming pipe samples during each resumed body and before
reading its report. A report whose print returned before a sample
must still be present if the reader has consumed no part of it.
An empty sample after a successful check can precede publication.
The next line alone cannot decide whether writer 2 passed its check.

Alternate the hosts at both CPU placements before, during and after
a native Rattle theorem action and Blood build. Require progress
around each loaded read from both compilers. Retain separate client
execution and runnable wait counters. Force writer 2 to wait before
the check or before reporting in separate controls. Expect the same
unexpected line after opposite check results. Change no timeouts.
