# Does the fixed reservation still cost CPU without huge pages?

**Keep the shipping listener unchanged.** All four mixed starts
with inherited settings missed quiet growth. All four passed with
huge pages disabled for that process. But all four staged fixed
upload runs still missed, and only one fixed CPU comparison kept
its sign when omitting any one paired period. Keep #257 open.

[First](first/) and [reverse](review/) at 971397c3 completed
117,885 checked successes with zero traffic errors. Both captures
and replay exited 1, retaining 13 misses in 32 starts. Nine misses
were under inherited settings and four under disabled settings.
The original peak, reset, refusal, credit and progress evidence
remains in the samples. Codex `root` ran the reverse order from
a separate archive on the same host and binaries and reproduced
the replay and 37 tests independently at 53fda8b7. The earlier
[11 misses in 20 starts](../fixed_stage/) also reproduced.

## Why a fresh process matters

In reverse mixed work the guard grew from 6,180 to 12,224 KiB.
Removing the 2,048 and 6,144 KiB of anonymous huge pages at
the two cuts leaves 4,132 to 6,080 KiB. This still fails by
1,534.8 KiB. Yet the actual disabled listener grew from 5,968 to
6,400 KiB, passing by 164.8 KiB. Timing, reuse, active work and
the initial footprint can all change. A subtraction cannot
predict the result. Disabled starts still missed three fixed
checks and one partial check. Meeting the fixed limit on the
disabled staged build required at least 18 KiB more recovery first
and 49 KiB in reverse at whole KiB resolution.

For variable mixed work, stage delivered 838 vs 1,620 replies/s
for guard in the first inherited run and 1,381 vs 1,144 in reverse.
The first driver spent 4.291 seconds runnable off CPU on stage and
3.786 on guard. In reverse those figures were 3.068 and 3.681.
These timings cannot separate individual server delays from load
on the driver. Do not recommend a process setting or a faster
implementation from these observations.

Next, supplement the fixed schedule with eight full uploads and
eight refusals without the concurrent GETs. Check whether the CPU
difference recurs when every successful response is an upload.
Keep the original combined schedules and 64-worker checks. There
is no sustained-load or release qualification here.

## Expected behavior before measurement

Use the same native [§657 builds](../fixed_stage/) for [#257](https://github.com/davidfowl/wirelab/issues/257).
Retain all three fixed, tiny and partial periods and both mixed
periods. Cross the two builds with the [listener-only control](../process_pages/)
in opposite orders. Both arms have one guarded idle return. Neither
is the shipping listener. Do not change host or client settings.

If anonymous huge pages are necessary for the mixed quiet misses,
the disabled listeners should pass every mixed quiet limit. Expect
a different outcome on fixed uploads. The earlier CPU increase on
fixed work came without any huge pages in the quiet samples.
Check the sign within each matched pair. A change of sign would
limit a claim about cost. Report wall-clock progress and client
scheduling separately.

Keep 10% growth from first quiet at every later reading, peak up to
startup plus 64 MiB, all original reply, credit, progress, elapsed
GET and stop checks. Preserve the post-quiet worker observations.
No warmup, change to allocator settings outside the one listener,
extra settlement or sustained load. Use 24 verified fixed uploads
as denominator only on the original fixed schedule. This charges
all active server work, including refusals and concurrent GETs.

## What the comparison tests

[Rattle's allocator](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L6-L23)
uses 2 MiB segments and 512 KiB units for its large mappings.
A mapping is neither a resident count nor a particular allocation.
The [launcher](../process_pages/launch.c) checks the inherited policy
and sets `PR_SET_THP_DISABLE` only in a child about to exec a listener.
[Capture](capture.py) checks the actual executable and the child's
and driver's Linux THP flags at startup and after every ordinary
quiet cut. Disabled snapshots must have zero anonymous huge pages.
An inherited flag permits huge pages but does not promise any.
A process change can also affect timing, memory layout and reuse.

The [replay](replay.py) keeps the earlier per-period bounds, maps,
task counters, CPU, progress, measured peaks and error checks.
[Balance.lean](../paired_pages/Balance.lean) compares equal period
indices. It computes the hypothetical excess after subtracting
anonymous huge pages at **both** endpoints. A fresh disabled run
can disagree even about whether growth passes. The observed
verdict always uses the unmodified RSS values. [Worker bands](../guarded_residency/)
are repeated after sampling. They bound the effect of newly present
pages near poll frames, without measuring the entire stack.

The [fixed driver](../../retention/fixed.py) holds eight full grants
before refusing eight more requests. It checks each uploaded
length and checksum, plus two replies to each of 20 other clients.
Each CPU value divides process CPU summed over the three active
periods by 24 completed uploads. This includes all simultaneous GETs,
refusals and worker activity. It cannot isolate time spent copying
a body or serving one client. The variable-work mixed driver reports
CPU per checked success instead.

[Cost.lean](Cost.lean) compares exact staged minus guarded period
CPU before rounding. A positive difference survives removing any
one matched period precisely when the total exceeds the largest
individual difference. The same rule with negated differences
tests a saving. This sensitivity check retains every period for the
actual verdict. Periods share a process and need not be independent.
[Mutations](test_cost.py) change clock arithmetic, denominators,
policy records and a measured miss. Moving one millisecond between
two periods still passes the aggregate checks and changes the CPU
inputs. No second clock authenticates those boundaries.

## Fixed schedule CPU

Active server ms per completed upload, including the rest of that
schedule. Delta is stage minus guard. The last column drops each
matched period in turn and divides the remaining difference by 16
uploads. Negative values favor the staged build.

| Order | THP | Guard | Stage | Delta | Range omitting one pair |
|---|---|---:|---:|---:|---:|
| First | Inherit | 41.176 | 38.158 | −3.018 | −4.897 to +0.066 |
| Reverse | Inherit | 51.391 | 42.800 | −8.591 | −17.362 to −1.926 |
| First | Disable | 53.817 | 56.701 | +2.884 | −13.969 to +19.432 |
| Reverse | Disable | 42.366 | 49.370 | +7.004 | −3.205 to +14.802 |

Under inherited settings stage used less CPU in both orders.
This reverses [§657](../fixed_stage/#what-the-fixed-memory-win-cost).
Under disabled settings it used more CPU in both. Only the reverse
inherited comparison kept its sign under every omission. Exposure
to huge pages during the active interval is unknown. Quiet samples
cannot establish that a particular allocator or kernel operation
caused these differences.

## Cold starts

Quiet RSS, anonymous huge pages at those cuts and high/ceiling
are KiB. High includes the concurrent sampler. The sampler can
miss short peaks. Rates, CPU per checked success, worst small GET
p99 and maximum use active work. Driver CPU and runnable wait
exclude the sampler thread. Review means reversed listener policy
and executable order.

| Order | Policy | Work | Build | Quiet | Huge | High / ceiling | Memory | Replies | /s | CPU µs/reply | p99 / max ms | Driver / wait ms |
|---|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|
| first | inherit | fixed | guarded | 2644 → 3440 → 5496 | 0 → 0 → 2048 | 31632 / 67232 | Growth | 144 | 132 | 6863 | 101.08 / 101.08 | 899 / 155 |
| first | inherit | fixed | stage | 2636 → 2820 → 2988 | 0 → 0 → 0 | 32976 / 67236 | Growth | 144 | 225 | 6360 | 111.78 / 111.78 | 403 / 147 |
| first | inherit | mixed | guarded | 4516 → 18936 | 0 → 14336 | 77268 / 67232 | Both | 19755 | 1620 | 775 | 57.00 / 287.34 | 6005 / 3786 |
| first | inherit | mixed | stage | 6656 → 12372 | 2048 → 8192 | 59752 / 67240 | Growth | 10373 | 838 | 1489 | 135.75 / 518.92 | 5549 / 4291 |
| first | disable | fixed | guarded | 3072 → 2832 → 3464 | 0 → 0 → 0 | 35216 / 67232 | Growth | 144 | 112 | 8969 | 247.30 / 247.30 | 883 / 339 |
| first | disable | fixed | stage | 2580 → 2724 → 2856 | 0 → 0 → 0 | 29936 / 67236 | Growth | 144 | 140 | 9450 | 170.17 / 170.17 | 769 / 200 |
| first | disable | mixed | guarded | 5244 → 4172 | 0 → 0 | 54348 / 67236 | Pass | 13226 | 914 | 1312 | 151.46 / 394.32 | 5571 / 4136 |
| first | disable | mixed | stage | 4652 → 4976 | 0 → 0 | 50128 / 67208 | Pass | 12909 | 1057 | 1412 | 111.65 / 407.92 | 5853 / 4071 |
| review | inherit | fixed | guarded | 3032 → 3228 → 2940 | 0 → 0 → 0 | 35600 / 67232 | Pass | 144 | 131 | 8565 | 288.64 / 288.64 | 744 / 246 |
| review | inherit | fixed | stage | 2540 → 2756 → 2820 | 0 → 0 → 0 | 32860 / 67236 | Growth | 144 | 129 | 7133 | 141.87 / 141.87 | 815 / 261 |
| review | inherit | mixed | guarded | 6180 → 12224 | 2048 → 6144 | 81064 / 66924 | Both | 14258 | 1144 | 1208 | 96.11 / 341.50 | 6409 / 3681 |
| review | inherit | mixed | stage | 4456 → 16748 | 0 → 12288 | 49484 / 67236 | Growth | 17427 | 1381 | 947 | 99.42 / 423.12 | 6858 / 3068 |
| review | disable | fixed | guarded | 2992 → 2900 → 3164 | 0 → 0 → 0 | 34704 / 67232 | Pass | 144 | 163 | 7061 | 71.46 / 71.46 | 698 / 110 |
| review | disable | fixed | stage | 2636 → 2884 → 2948 | 0 → 0 → 0 | 33020 / 67236 | Growth | 144 | 163 | 8228 | 112.25 / 112.25 | 635 / 209 |
| review | disable | mixed | guarded | 5968 → 6400 | 0 → 0 | 56248 / 67232 | Pass | 15387 | 1225 | 1060 | 255.93 / 428.14 | 6130 / 3554 |
| review | disable | mixed | stage | 4976 → 4860 | 0 → 0 | 42284 / 67236 | Pass | 11094 | 888 | 1370 | 130.93 / 490.00 | 6971 / 2648 |

| Order | Policy | Work | Build | Quiet | Huge | High / ceiling | Memory |
|---|---|---|---|---:|---:|---:|---|
| first | inherit | tiny | guarded | 2268 → 2264 → 4424 | 0 → 0 → 2048 | 5824 / 67236 | Growth |
| first | inherit | tiny | stage | 2272 → 2288 → 2436 | 0 → 0 → 0 | 3812 / 67236 | Pass |
| first | inherit | partial | guarded | 2544 → 2544 → 2636 | 0 → 0 → 0 | 32536 / 67232 | Pass |
| first | inherit | partial | stage | 2392 → 2572 → 2548 | 0 → 0 → 0 | 32788 / 67236 | Pass |
| first | disable | tiny | guarded | 2264 → 2288 → 2284 | 0 → 0 → 0 | 3700 / 67232 | Pass |
| first | disable | tiny | stage | 2308 → 2356 → 2352 | 0 → 0 → 0 | 3760 / 67176 | Pass |
| first | disable | partial | guarded | 2688 → 2880 → 2580 | 0 → 0 → 0 | 33276 / 67232 | Pass |
| first | disable | partial | stage | 2524 → 2568 → 2624 | 0 → 0 → 0 | 34568 / 67240 | Pass |
| review | inherit | tiny | guarded | 2308 → 2316 → 2312 | 0 → 0 → 0 | 5736 / 67232 | Pass |
| review | inherit | tiny | stage | 2304 → 2324 → 2360 | 0 → 0 → 0 | 7776 / 67240 | Pass |
| review | inherit | partial | guarded | 2532 → 2584 → 2748 | 0 → 0 → 0 | 33984 / 67236 | Pass |
| review | inherit | partial | stage | 2576 → 2640 → 4656 | 0 → 0 → 2048 | 42324 / 67228 | Growth |
| review | disable | tiny | guarded | 2336 → 2260 → 2304 | 0 → 0 → 0 | 3672 / 67232 | Pass |
| review | disable | tiny | stage | 2324 → 2228 → 2388 | 0 → 0 → 0 | 3804 / 67236 | Pass |
| review | disable | partial | guarded | 2328 → 2504 → 2768 | 0 → 0 → 0 | 35336 / 67232 | Growth |
| review | disable | partial | stage | 2600 → 2484 → 2504 | 0 → 0 → 0 | 30324 / 67236 | Pass |

## Reproduce

Use [the §657 publications and prerequisites](../fixed_stage/BUILD.md)
at 6e2b5ee2. The Rattle source and these diagnostic inputs were
unchanged at 4fb95d99. We reused the native publications and
compared their verdicts and hashes again. The launcher compiled
byte-identically. The guard proof, idle and handover TLC models and
counterexamples retain the [same scope](../guarded_residency/#what-the-guard-actually-protects).
This comparison adds no synchronization. It does not demonstrate
eventual cleanup or sustained-load behavior.

From a full checkout, set `n` to the directory from §657. Use
fresh output paths. This machine denied namespaces, so both agents
serialized the commands on the same host without the namespace
launcher. Run the two commands separately to retain failing exits.

```bash
source env.sh
p=bench.soak.rattle.worker_recovery
m=$p.stage_pages
w=$PWD/bench/soak/rattle/worker_recovery
out=$(mktemp -d)
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
cmp "$out/launch" "$n/launch"
(cd "$n" && sha256sum -c "$w/fixed_stage/hashes")
for app in guarded stage hold; do cmp "$n/$app" "$n/$app.verdict"; done
flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$m.capture" "$n" "$out/first"
flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$m.capture" "$n" "$out/review" --reverse
python -B -m "$m.replay" "$out"
python -B -m "$m.replay"
python -B -m unittest "$m.test_cost" "$p.paired_pages.test_pairs" "$p.fixed_stage.test_stage"
```
