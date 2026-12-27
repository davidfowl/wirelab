# Does the fixed reservation still cost CPU without huge pages?

## Expected behavior before measurement

Use the same native [§657 builds](../fixed_stage/) for [#257](https://github.com/davidfowl/wirelab/issues/257).
Retain all three fixed, tiny and partial periods and both mixed
periods. Cross the two builds with the [listener-only control](../process_pages/)
in opposite orders. Both arms have one guarded idle return. Neither
is the shipping listener. Do not change host or client settings.

If anonymous huge pages are necessary for the mixed quiet misses,
the disabled listeners should pass every mixed quiet limit. Expect
a different outcome on fixed uploads. The earlier CPU increase on
fixed work came without any huge pages in the quiet samples.
Check the sign within each matched pair. A change of sign would
limit a claim about cost. Report wall-clock progress and client
scheduling separately.

Keep 10% growth from first quiet at every later reading, peak up to
startup plus 64 MiB, all original reply, credit, progress, elapsed
GET and stop checks. Preserve the post-quiet worker observations.
No warmup, change to allocator settings outside the one listener,
extra settlement or sustained load. Use 24 verified fixed uploads
as denominator only on the original fixed schedule. This charges
all active server work, including refusals and concurrent GETs.
