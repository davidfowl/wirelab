# Where does fixed memory growth remain?

## Expected behavior before measurement

The [§663](../fixed_phases/) middle quiet sample in the reverse
guarded split run grew by 588 KiB in anonymous mappings marked
`nh`. Even allowing all fresh pages from the 65-page worker bands
left 246 KiB over the limit. That archive has no observations of
the rest of the mappings. Use new processes and both existing
diagnostic builds. Keep the fixed schedule, split control, both
page policies, all 64 workers and every previous gate.

A worker region spans 2,051 pages on this build under the
[thread layout assumptions](../live_buffer/body_size/workers/maps/).
The idle preflight on the guarded build found all 64 poll frames
spaced 2,051 pages apart inside **one** mapping. It had an extra
512 pages. Test whether growth lies inside worker regions, in the
rest of the same mappings, or in separate anonymous mappings.
Check the full region around each blocked frame against the
existing band. Compare changes at both later quiet cuts. If even
crediting all growth in mappings containing the frames cannot
cover the miss, a worker stack change alone would be insufficient
under this accounting. Do not adjust any measured verdict.
