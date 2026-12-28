# How much of the split wait changes with CPU placement?

## Expectation before the run

For #303, keep the guarded public Blood example, all eight request
workers, eight seats, and the existing split workload. Compare two
placements within CPUs 0 and 1. Both programs may use either CPU in
the shared case. In the separate case, restrict the driver to CPU 0
and the server to CPU 1. This changes the parallelism available to
each process as well as contention between them.

The client already requests 39 pauses of 30 ms before sending a last
suffix. With a lead of roughly 200 ms, scheduler delays on either side
can consume the remaining 30 ms. Separating processes might reduce
delays before that suffix, but it could also lengthen exchanges. Keep
the deadline strictly below one second in both placements. A placement
that passes cannot erase a miss on the ordinary shared gate.

Pair one, two and four watches with both placements, then repeat in
opposite order. Run this sequence once untraced and once with client
timestamps. Verify actual affinities around each wave and check the
existing dispatch accounting and ordered incumbent replies. Record
server CPU, client CPU and process peak RSS separately. Cgroup CPU
and throttling deltas include unrelated work. They cannot identify
which process ran late. No change to the server, protocol or admission
policy is under test here.

## What changed

[The diagnostic](placement.py) runs the original [split trial](../split.py)
through the public example launcher. Each launch checks every live
thread's affinity before and after the wave. The driver's request
threads inherit its mask when they start and join before the last
sample. This cannot detect transient mask changes or identify which
eligible CPU ran a particular thread. The captured cgroup counters
span the wave, excluding listener startup and shutdown. Process CPU
uses the split trial's existing clocks.

Separating the processes left **20 of 24 waits late**, against 15
of 24 when both programs could use both CPUs. Across the [forward
order](placement.jsonl.gz) and [independent reverse](placement-reverse.jsonl.gz),
14 adjacent pairs missed in both placements. Shared was faster in
13 of 24 pairs. Switching placement alone did not resolve admission.
Keep the ordinary gate unchanged.

Each row pools the three watch counts. CPU and peak server RSS are
medians across 12 launches. The last two columns are medians across
the six traced launches in milliseconds.

| Order | Placement | Passes at 1 / 2 / 4 watches, of 4 | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB | First suffix attempt | Attempt to verified waiter |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Forward | Shared | 1 / 1 / 2 | 1161.022 | 90.51 | 87.58 | 2848 | 1008.472 | 1.910 |
| Forward | Separate | 0 / 1 / 0 | 1096.677 | 65.42 | 58.40 | 2798 | 1017.509 | 2.133 |
| Reverse | Shared | 2 / 1 / 2 | 1384.510 | 136.00 | 128.66 | 2830 | 995.009 | 3.076 |
| Reverse | Separate | 1 / 2 / 0 | 1360.390 | 147.30 | 177.99 | 2832 | 1081.742 | 6.093 |

The first final suffix attempt came too late in 17 of the 18 traced
misses. In three of these, even the shortest budget of actual client
sleeps less that client's head start exceeded one second. The
exception was a shared one-watch case in reverse, with the first
attempt at 997.108 ms and another 3.172 ms to the verified reply.
Each trace verified 328 incumbent replies. The other 17 misses were
untraced. The cgroup reported a 400,000 µs quota per 100,000 µs and
no increase in throttled periods or throttled time in any wave.
That still allows scheduling delays.

At two shared watches, the worst forward trace took another 102.201 ms after
the first final suffix attempt at 1,058.820 ms. The client verified
its announced last reply at 1,059.842 ms. Four clients in that trace
received an announced close at round 40 and reconnected. Several
other replies were verified between 1,158 and 1,163 ms. These marks
cannot locate the server's accept or distinguish delay in the
waiter's client thread from delay on the server.

## Reproduce

Use the same Blood environment and exclusive timing lock. Verify the
guarded public example via `public.PIN`. Use fresh output paths and add
`--reverse` to both capture and replay for the opposite order. The
recorded captures and [dispatch replays](../dispatch.py) exit 1.
Replay checks the pinned build, placement, unrounded deadline and
traces, then runs the existing Lean accounting.

```bash
m=bench.blood.current_refill.global_watch
flock "$lock" taskset -c 0,1 python -B -m "$m.placement" "$out/placement.jsonl.gz" --capture "$D/stores/blood-example"
flock "$lock" python -B -m "$m.placement" "$out/placement.jsonl.gz"
flock "$lock" python -B -m unittest "$m.test_placement"
```
