# Will a 4 KiB reader reduce the guarded listener's footprint?

For [#257](https://github.com/davidfowl/wirelab/issues/257)
keep the prior [guarded 32 KiB collector](../shared_idle/),
64 workers and the same one-shot idle cleanup. Change only the
capacity requested for a bare connection. Keep a reader with
buffered bytes intact over handoff. RFC 9112 §§2.2, 6.3, 7.1
and 9.3 require correct parsing, body boundaries and ordered
successors under additional refills. Preserve charge through
completion and require progress even with all 32 MiB held.

Test a disposable native 4 KiB reader against the existing
8 KiB guarded listener. Check each line and upload boundary,
then compare fixed, one-byte, paused and mixed cold starts in
both orders. Keep the unchanged first quiet RSS plus 10%,
startup plus 64 MiB peak, two-second limit, response and
per-client progress checks. Reject promotion on any miss.
