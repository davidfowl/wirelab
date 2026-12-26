# Which side of the stop pipe crossed the deadline?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Earlier missed stop](../cost/)

## Expected behavior before running

Keep the portable mixed expiry schedule. Start three 16 MiB responses,
resume writers 2 and 3 in order, leave 1 paused. Require both written
reports within the 1,000 ms grace, interruption of 1 and observation of
`stopped TimedOut 0` within 2,000 ms of sending stop. The ordinary
test must also restart successfully. No restart credit after a timeout.

In a disposable .NET 11 build, time the listener result, join of writer
reports, trace dump and stop write separately. Measure reader CPU and
runnable delay around the stop line. A 1,200 ms pause after the dump
should put the write beyond the limit. The same pause after receiving
the line should leave receipt timely but still fail the portable check.
In both cases preserve the actual timeout. Neither control identifies
the cause of the previous missing trace or the original writer mismatch.

Repeat without delays before, during and after concurrent Rattle and
Blood builds. The compilers must make progress during each resumed read.
They provide contention only. This test concerns the .NET adapter.
