# Where does quiet memory grow?

[#257](https://github.com/davidfowl/wirelab/issues/257) · [Worker coverage](../)

Keep the local cold-start rule. The higher of the second and third
quiet RSS readings must stay within 10% of the first. Keep the original
peak, deadline, credit and progress checks. Preserve the fixed number
of GETs, uploads, probes and successors for each wave and the same
worker counters. Do not reset the baseline or force extra release.

First vary the worker count on an idle listener. Look for a group of
anonymous mappings whose virtual size grows with the number of
threads. If this group can be separated, compare its resident growth
with that of other mappings at the three regular quiet samples. If
groups overlap, keep the ambiguity. Mapping sizes alone do not assign
pages to a particular worker or allocation.

## Predictions for an independent repeat

The initial idle ladder gave 547,616 KiB of unnamed `nh` mappings at
64 workers. In the first 4 KiB control that grew to 656,372 KiB then
678,944 KiB. Test this prediction on every quiet sample in a repeat
with the same executable, page size and stack limit.

* Add **2,052 KiB of virtual space** per worker with a recorded head
  to the 64-worker idle value. This would fit one 4 KiB local heap
  and one page-rounded 2 MiB segment. The stacks already exist at idle.
* Expect net resident growth between quiet samples in `nh`, including
  after its virtual size has stopped rising. Check changes in the other
  groups separately. Keep any disagreement with the existing VmRSS.
* For 4 MiB uploads, with release skipped or done while bodies are
  held, expect 8 × 4,608 KiB of extra virtual space without either
  huge-page flag, compared to the 4 KiB starts. Check whether it goes
  away with release after the replies.

These are predictions for this diagnostic. Do not use them as limits,
as proof of ownership or to subtract memory from the original verdict.
