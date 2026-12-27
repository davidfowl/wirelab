# Does the narrower Rattle gate help with equal completed work?

## Expected behavior

In [§637](../paired_pages/) fewer workers first read bytes, yet
delivery and server CPU changed direction. The fastest mixed start
delivered over three times as many replies as the slowest. Hold
the completed work fixed on the three [§635 builds](../worker_accept/).
Keep the previous timed workload, its resets and its failures separate.

Follow RFC 9112 [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3),
[§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) and
[§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3). Check the
exact payload or upload result, consume each response before the
next request and retain all 20 steady connections for 102 replies
apiece. Keep the full 32 MiB credit challenge with eight large
uploads and eight refusals. Expect 2,048 completed replies per
period. Time cannot select which requests to drop.

Keep the same three cold periods, 10% quiet-growth ceiling from
period zero including the middle sample, peak at most startup plus
64 MiB, two-second small GET limit, body credit recovery, settlement
and stop check. Run both orders with the original inherited page
policy. Expect narrow to expose fewer readers. Require repeatable
progress and CPU as well as bounded memory before promotion. Use
the same native verdicts. No changes to shipping or the historical
harness.
