# How much can one worker keep after a burst?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Last-refund comparator](../size_class/)

## Expectation before measurement

Preserve RFC 9112 §§6.3 and 9.3 body boundaries and successors,
the charged budget through each reply, the quiet 10% growth rule,
both existing peak allowances, and the two-second GET deadline.
Keep all rotating, held and tiny schedules. Do not promote on a
miss. No forced settlement, warm-up or extra cleanup step.

When new bytes actually overflow 8 KiB, a known fixed body can skip
all intermediate heap classes and ask for the charged size. An
unknown chunked body can use at most five intermediate capacities,
each at most twice the confirmed prefix. Ask for 4 MiB only on actual
overflow beyond 258,048 bytes for that chunked limit. Never resize
past existing capacity on a speculative direct read in this range.
Keep the same last-refund action to isolate the collector.

## Why separate fixed and chunked bodies?

The pinned Rattle [allocator bins](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L24-L63)
change at 8 KiB. An upload that moves between workers can cause
multiple owners to allocate intermediate blocks. A known length
permits [skipping](compact.patch) those intermediate allocations. A
chunked request with a 4 MiB charge could end before even a second
byte. Always jumping to the full limit would also violate the
[existing small input check](../size_class/capacity.py). Instead,
choose the first fitting stage among 16,384, 32,768, 65,536, 131,072
and 258,048 bytes before entering the large class. The last value is
the [small block boundary](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20).
Use the original growable vector for larger configured limits above
4 MiB. The ready handler still owns the final vector.

[Compact.lean](Compact.lean) proves the resulting class on a fixed
body above 8 KiB and a chunked one with the default 4 MiB limit.
The class through 258,048 bytes stays below twice the confirmed
length once that length exceeds 8 KiB. The initial capacity is zero.
A successful append never exceeds the charge. The read path may
offer only spare capacity to the direct read. A blocked buffered
read calls no acceptance closure. Assume exact byte capacity from
successful reserve_exact and no other growth. The pinned allocator
can map larger regions and keep pages after drop. This proof cannot
bound process RSS. A slow fixed upload that reaches 8,193 bytes can
retain slots for all 4 MiB on this path.
