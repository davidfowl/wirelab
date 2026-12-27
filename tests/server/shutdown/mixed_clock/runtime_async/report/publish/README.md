# Did the listener finish before the stop line was late?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous comparison](../)

## Expected behavior before capture

Keep the [mixed shutdown schedule](../../../../../../../conformance/shutdown.py).
Pause three 16 MiB responses. Resume 2 then 3 and require complete
bodies, EOF and matching reports during the same 1,000 ms grace. Leave
writer 1 paused until interruption. Require stop within the original
2,000 ms total allowance and a successful restart. Preserve every
portable failure, including a complete body with the wrong report.

Run the same [paired compiler plan](../capture.py) on the ordinary and
traced .NET 11 adapters. Reuse the original body and report sampling.
Measure listener return, report join, diagnostic output and stop
publication in the same process. Include the stop read during failure
recovery without resuming any additional peer. Check each rounded
recovery timestamp against the underlying line reads. Distinguish
a delayed reader from delayed host publication with separate controls.
The earlier writer controls must still give the same first unexpected
line after opposite final checks. No timing allowances change.
