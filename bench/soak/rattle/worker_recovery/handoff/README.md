# When can another worker take the next connection?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) asks whether
returning memory after a large buffered request delays the next wave.
The [earlier ordinary EOF](../targeted/#what-happened-before-the-complete-comparison)
is still unexplained. This is a short diagnostic of the Rattle worker loop.

## Expected behavior

Under the local [connection policy](../../../../../spec/CONNECTIONS.md),
a worker must give up its slot and address lease before optional cleanup.
It cannot accept again until it has finished cleanup. Another worker may
accept in the meantime. A free slot alone cannot tell us which happened.
Following RFC 9112 §9.3, check the reply on the same connection after
each upload and preserve each steady client's socket across all three waves.
A completed client write alone does not establish server progress.

Compare retirement alone and the [targeted rule](../targeted/Retire.lean)
at the same replacement rate. Keep the two-second GET limit, full body
credit, quiet resources, startup plus 64 MiB peak and 10% quiet growth
checks. Report misses even if every reply arrived. Neither mode qualifies
a release or replaces the uninstrumented runs.
