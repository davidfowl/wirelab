# Would one immutable Date per process help the public writer?

## Before measuring

RFC 9110 §§5.6.7 and 6.6.1 require IMF-fixdate from the sender and the
best available approximation of generation time. Keep the [earlier
experiment's](../../../dotnet/date/) stronger local rule. Sample UTC
once per response. Send exactly the 29 bytes the current writer would
produce for that sample, including during rollback. Do not let one
writer overwrite a date in another response or a borrowed buffer.

A process-wide immutable value might avoid the previous thread-local
lookup cost. Expect fewer cycles on a hit but extra allocation on a
miss. Test both, including overlapping publication. Compare current C#
and this one edit in the same [paired host](../../../paired/), beside
terminal Kestrel. Repeat each binary within each round. Preserve the
host's server GC, tiering setting, every 64th close, four senders, 3 B
and 64 KiB cases and strict byte checks. Keep process CPU, client
dispatch, allocation, throughput, resident memory and latency separate.

Run six rotations. Keep the existing 10% tie range for paired CPU.
Require a reduction beyond both stock repeats and their spread in at
least five rounds per size before considering a speed claim. Retain
tail changes and sign reversals. No result waives the writer proof.
