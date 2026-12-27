# Can the first large fixed reservation avoid retaining worker pages?

For [#257](https://github.com/davidfowl/wirelab/issues/257), compare
the [§650 guard](../guarded_residency/) against that same worker loop
with only a fixed upload allocation change. Keep all original growth,
peak, response, credit, progress and shutdown checks in both orders.
No barrier in the measured listener. No changes to shipping sources.

RFC 9112 §§6.3, 7.1 and 9.3 require preserving framing and ordered
reuse. Only a fixed body gives the final size here. For grants from
256 KiB to 4 MiB, request a minimum 256 KiB after 16 KiB of actual
content. Cap the last growth before a doubling would exceed the
grant. Do not change direct offers, zeroing, reads, deadline credit,
park handling, trailers, or any chunked request. Check held credit
and read widths across two pauses, and at either side of the size
boundaries. Expect fewer writes into medium worker-local pages.
The extra reservation costs space for paused bodies. Neither address
placement nor resident bytes follows from vector capacity.

## Why this one reservation

[§650](../guarded_residency/) missed both fixed and both equal-work
starts. The first equal quiet RSS rose by 680 KiB at the middle
cut with 38 readers, no huge pages, and the same total mapped size
in the no-huge-page group. Even subtracting the fresh pages around
worker poll frames left a miss of 184 KiB. The earlier [two passes](../return_credit/)
could not guarantee reclamation.

In the pinned Rattle allocator a [large block](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L22)
starts above 258,048 bytes at usual alignment. The first 256 KiB
reservation can move subsequent writes out of the worker's medium
pages. A [trim](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L740-L755)
considers empty local pages. It cannot reclaim live blocks or drain
a different live worker's heap. [Clearing spares](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/vacant.rt#L186-L219)
can still leave a shared spare segment. Thread-local metadata also
survives. An unmap of one large block cannot establish how much
memory a later worker will reuse.

[Earlier staging](../worker_pages/) changed which reads went directly
to body storage, the chunked path and worker activation. This
[patch](stage.patch) leaves all three alone. The [server](../../../../../src/rattle/src/lib.rs#L1329-L1396)
charges the fixed size before 100 Continue and restores a parked
body with its cursor. [Collection](../../../../../src/rattle/src/request_body.rs#L129-L156)
has both total size and accepted length after a successful step.
It can request at least 256 KiB once. If a future doubling
would exceed the total, it requests the total when less than one
maximum direct window remains. Only the original resize
initializes the offered bytes. An interrupted read cannot trigger
either extra reservation. The ordinary resize itself can still
allocate before a direct read parks.

[Stage.lean](Stage.lean) proves each additional minimum is greater
than current capacity, at most 16 times actual content and within
the fixed total. At the first crossing the prior length is below
16 KiB and the read accepts at most 64 KiB. Under exact allocation
and ordinary growth limited to the larger of double capacity and
the amount needed, the following offer then stays within the grant.
This does not bound allocator overhead, copies during movement,
or the physical capacity returned by `reserve_exact`.

[Controls](controls.py) replay actual fixed read counts through
the Lean offer model. A pause resets the window. These one-worker
probes separate header, upload and credit markers. The mapping
check uses cumulative bytes read on that worker. An unrelated
mapping of the same size at the same offset could fool it. These
measurements do not count every allocation or prove who retained a
page at a later quiet cut.

[Reproduce the build and comparison](BUILD.md).
