# Does packing the cursor slow ordinary requests?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Stock comparison](../packed/)

## Expected behavior

Keep the [§638](../../../../docs/JOURNAL.md#638--can-blood-save-its-place-without-a-larger-slot)
request shapes and deadlines. RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Test the cost of encoding the scan offset
alongside the connection place. Give both native examples the same
rounded buffer transfer policy and LF cursor. Require identical
work counts at all observed cuts and keep the strict one-second
probe deadline. The packed build should preserve ordinary GET/s
and p99 on both CPU placements. Keep the prior stock comparisons
open even if the layouts agree.
