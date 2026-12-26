# Does a parked upload need room for its next read?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Credit checks](../)

## Expected behavior before capture

Keep the [local charging policy](../#expected-behavior-before-capture)
and the same two partial uploads. Preserve one grant per upload,
decoded bytes (RFC 9112 §§6.3 and 7.1), checksums, refusal, ordered
successors and shutdown. The worker may change when an upload resumes.
The decoded length and vector capacity at the end of a parked visit
must be the starting length and capacity on the next visit. Only the
current worker may change the vector.

In two temporary copies, observe the worker, length and capacity around
each collection visit and the worker returning from the synchronous
handler. Compare the existing resize before a direct read with moving
it inside the read callback. A skipped callback should no longer grow
the vector for that read. A callback that waits and times out may
still grow it. Check the 8,192-byte pause in each framing on one
worker and four. Keep the 10% quiet RSS growth check, both existing
peak plans, two-second GET bound and every failure in the separate
finite memory regression. No sustained qualification.

## Additional control after the first capture

All four immediate four-worker cases finished without a park. Two spare
workers could handle the probes. To exercise handoff with those slots,
hold the two prefixes for an extra 150 ms after the refusal and its
credit check. This exceeds the initial 100 ms patience in phase.rs
but keeps the original two-second body timeout. Expect both uploads
to park. A new visit may still run on the original worker. Use the
trace to check this, rather than assuming a sleep proves migration.
Retain both schedules separately.
