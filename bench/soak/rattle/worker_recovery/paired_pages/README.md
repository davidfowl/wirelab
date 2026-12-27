# Does disabling huge pages rescue either Rattle gate?

## Expected behavior

Keep the two native [§635 gates](../worker_accept/) and change
only whether the listener process may use transparent huge pages
(THP). [§630](../worker_pages/) tested earlier code. Run inherited
and disabled eligibility with the same executables in both orders.
Do not change the driver, global policy, runtime or shipping server.

The reverse mixed runs in §635 exceeded their limits by less than the added huge
pages on both builds. If those pages are necessary for such a miss,
there should be no mixed growth miss without them. Conversely both
partial-upload misses on the wider gate came with zero huge pages.
We expect disabling THP alone to leave a risk of growth there.
Compare the same-size waves before interpreting the variable-work
mixed results. Check distinct workers and returning readers along
with residency. A different schedule can change all three.

Apply #257 to each cold start separately. Allow up to 10% growth
from the first quiet reading at every later reading, peak RSS at
most startup plus 64 MiB, and the existing two-second GET limit.
Keep the credit, exact reply, per-client progress, stop and
sampler checks. Compare active replies per second and process
CPU per reply. Keep driver scheduling separate. A memory reduction
that costs progress or CPU is insufficient for promotion.
