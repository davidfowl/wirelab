# Does quiet growth require large bodies?

[#257](https://github.com/davidfowl/wirelab/issues/257) · [Earlier result](../first_slice/)

RFC 9112 §6.3 requires receiving the full declared length. Pause eight
fixed uploads just before their last byte. The local 32 MiB budget
must keep each full length charged until completion. Expect 32,736 KiB
free for eight 4 KiB uploads and zero for eight 4 MiB uploads. Keep
all eight vectors live across the same concurrent GETs. Check every
checksum and successor, then require full credit before release.

If the remaining 580–632 KiB of growth needs large payloads, reducing
them by a factor of 1,024 should bring the small case within the same
10% quiet limit. Compare absolute changes too. Keep connection counts,
worker count, peak allowance, deadlines and cold observations unchanged.
