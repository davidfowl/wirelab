# Can an upload resume at the usual read width?

## Expected behavior

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257).
Keep the RFC 9112 §§6.3, 7.1 and 9.3 request boundaries and ordered
successors. A charge covers the paused vector until completion or
cancellation. Keep one reservation across both pauses. Use 64 workers
and require all 64 to reach separate blocked handlers when necessary.

[On the previous listener](../resident_entry/) an upload paused after
16–32 KiB could leave the allocating worker's heap. The 256 KiB
capacity request mapped a 512 KiB unit, yet the resumed body needed
five more reads in each of four probes than the older staged build.
Once a buffered append crosses the local limit, request the space
the ordinary staged append would request then. Keep the previous
16× bound on requested capacity with the eight-byte floor. No change
to the offer at a direct read or to a small grant.

Test the unmodified post-#323 listener and a disposable build with
that repair, the earlier guarded idle release, and the [gate for
inactive workers](../active_return/). Compare the same binaries
under inherited eligibility and the [listener-only Linux control](../process_pages/).
Read the setting back on the actual listener and keep the client
eligible throughout. Require zero anonymous huge pages in every
disabled quiet snapshot. Keep all ordinary limits regardless of
policy. No change to any machine setting.

Keep cold fixed, tiny, partial and mixed bursts. Reject a later
quiet reading above 110% of first quiet, a sampled peak above
startup plus 64 MiB, slow GETs over two seconds, lost progress or
credit, incorrect replies and unclean exits. No additional waits,
warmup, change to workloads, or sustained load.
