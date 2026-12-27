# Is the first fixed-body reservation enough?

## Expected behavior before measurement

Keep both [§672](../worker_spans/) diagnostics and the original
driver verdicts. Add one disposable Rattle variant. As in
[§657](../fixed_stage/), after a successful read of fixed content
reserve at least 256 KiB only when at least 16 KiB have arrived,
the declared length is 256 KiB through 4 MiB and capacity is
still below 256 KiB. Let ordinary growth handle every later read.

The first reservation should avoid the medium allocations
associated with the larger resident amounts in separate 2 MiB
mappings. It might also restore the ordinary excess capacity near
the final length. Keep maximum RSS at startup plus 64 MiB,
both later quiet readings within 10% of the first and every
credit, checksum, progress and stop check. Compare active server
CPU separately from driver scheduling. No shipping changes.
