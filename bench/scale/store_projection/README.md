# Can the store keep one field and serve the same requests?

## Expected behavior before timing

The [C# comparison store](../../../comparison/boundary/csharp/Program.cs)
uses exactly one initial field. On an existing key, keep its literal
If-None-Match wildcard test for GET and HEAD (RFC 9110 §13.1.2).
Preserve a missing key, ordinary and conditional replies, all checked
payload bytes, response framing, PUT trailers and successors on the
same socket. This fixture has no general entity-tag evaluator. Keep
application data independently owned and all parser checks enabled.

Compare a disposable copy selecting only that name with the unchanged
store using the same .NET 11 library. A deliberately wrong selection
should still pass an ordinary GET, then fail both conditional methods.
Supplying the neighbor alone should still return 200 because the
handler checks the name too.
Keep the existing server GC configuration and runtime tiering defaults.

Measure 3-byte and 64 KiB GETs, plus the small reply with 50 fields,
on four open sockets. Repeat both stores and pinned one-worker nginx
in five shuffled rounds. Measure server CPU per verified reply, driver
CPU and scheduler wait separately, PSS, latency and reconnects. Use
the existing 10% CPU threshold beyond the control spread in every round.
Keep the original 20,000/40,000 and 5,000/20,000 warm/measured counts.
A change confined to the comparison store cannot establish a faster
HTTP library. This comparison neither changes startup nor settles the
full scale matrix.
