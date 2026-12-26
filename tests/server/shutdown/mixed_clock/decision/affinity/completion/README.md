# When does the producer give up its response buffer?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous report snapshots](../)

Keep the local mixed-expiry policy. Readers 2 and 3 must finish in
order within one shared second, including the original EOF and report
checks. Keep reader 1 paused and the separate stop allowance. Preserve
the portable verdict, restart check and both compiler progress checks.

A successful [SendAsync](../../../../../../../src/csharp/HttpResponseBody.cs#L124-L207)
returns from the socket helper before resetting the buffer. The writer
must clear busy under the lock before its public task can complete.
[ProduceAsync](../../../../../../../src/csharp/HttpResponseBody.cs#L253-L283)
must wait for the lease before disposing the buffer. It can observe
cancellation while the write is pending. Check whether the long gaps
after the last deadline check precede reset, span the end of the lease,
or follow it. Try to observe both task states at disposal. Do not infer
a task outcome from the client's EOF or the disposal alone.
