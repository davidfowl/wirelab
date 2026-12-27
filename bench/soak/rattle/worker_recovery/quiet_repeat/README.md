# Do the mixed deadline misses recur on a quieter host?

Use the [same two native builds](../return_credit/) and the original
mixed protocol for #257. Keep both rejected observations. Check
every response, per-client progress, 32 MiB credit return, clean
shutdown, two-second small GET limit, 10% quiet growth and startup
plus 64 MiB peak. Test two guarded passes then one, each against an
ordinary cold listener in that order. No warmup or system changes.

## New reservation to test

Try an earlier first shared allocation on a separate native build.
Use the [guarded stage](../shared_idle/) without counters, with its
existing single cleanup policy. Keep the staged vector worker-local
through 16 KiB instead of 32 KiB for grants above the pinned small
block limit. Then use up to 256 KiB, then the original 524,192 bytes,
then the charged size. No new timer or synchronization.

The goal is to reduce local allocations across workers, while keeping
the same first 512 KiB mapping and final remap on fresh listeners.
Keep the original accepted-length bounds, exact charge, ordered
successor replies, recovery, peak and progress checks. The existing
direct read still needs room for the whole offer. No additional
allocation for a read returning zero. Short fixed grants and one-byte
chunked bodies should remain unaffected.
