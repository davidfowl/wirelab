# Can Fill carry one fewer reference across the idle wait?

[Experiment](../) · [Edit](edit.py) · [Controlled traces](../../../../../../spec/vigil/traces/idle_retry_reload.trace) · [Unforced waits](quiet/) · [Heap](frames.jsonl)

Wire already owns the transport for the connection's lifetime. The
[first retry](../edit.py) also keeps the pattern variable `watched`
across the empty read. The [second build](edit.py) reloads that field
after the await. It pays for a cast to WatchedStream. All other code,
including the nonblocking attempt and its cleanup, stays the same.

| JIT measurement | Stock | First retry | Reload |
| --- | ---: | ---: | ---: |
| Fill, shallow bytes | 104 | 128 | 120 |
| All measured frames at idle, bytes | 955,072 | 979,072 | 971,072 |
| All measured frames after G, bytes | 1,147,072 | 1,171,072 | 1,163,072 |

In each pair, both launch orders gave the same frame sizes. Reload
saved eight bytes per suspended Fill compared with the first retry.
That still leaves 16,000 extra bytes across 1,000 clients. All 16,000
GETs in the second census passed, with no positive receive windows at
the idle snapshots. See the [first census](../heap/) for methodology.

Both libraries passed the managed consumer groups, progress checks,
535 native EOF cases and 45 native field and reuse GETs each. In these
[traces](../../../../../../spec/vigil/traces/idle_retry_reload.trace), `retry` is the reload build. All three of its
waits had no destination storage. The distinct stock build again held
8 KiB in all three. The [compiled race](../race.py) also passed eight
times on reload. All eight runs of the altered build went back to
sleep with a complete GET waiting. These checks exercise Linux
loopback sockets. They do not measure the cost of a deployment.

## Did reloading help under load?

**The CPU targets passed. Both memory targets still failed.** We
kept the original requirement to beat both controls on memory in all
six rounds. This variant managed three out of six at both checkpoints.
Keep the shipping reader. The candidate resolves the specific empty
wait target in the [controlled](../../../../../../spec/vigil/traces/idle_retry_reload.trace) and [unforced](quiet/)
tests. It has not shown a reliable whole-process advantage.

The [new pair](trials.jsonl) used the [same workload](../#does-the-retry-have-a-cost)
with fresh builds and all six launch orders. All 2,156,000 GETs passed
including warmup, final reuse and diagnostic launches. All 2,112 wave
decisions agreed with Lean. No throttled periods were observed.

| Median over six ordinary launches | Stock | Reload | Identical stock repeat |
| --- | ---: | ---: | ---: |
| End PSS, MiB | 16.28 | 15.15 | 16.08 |
| Empty PSS, MiB | 16.34 | 15.59 | 16.47 |
| Server CPU, µs/paced GET | 13.24 | 13.56 | 13.66 |
| Server CPU including setup, µs/GET | 14.54 | 14.84 | 15.09 |
| Driver CPU, µs/paced GET | 18.68 | 18.17 | 19.15 |
| GET/s at this pace | 20,135 | 20,142.5 | 20,137.5 |
| Dispatch p99, ms | 22.67 | 16.85 | 21.08 |
| Exchange p99, ms | 26.81 | 21.51 | 22.09 |
| Scheduled p99, ms | 64.38 | 44.07 | 64.83 |
| Total late waves | 22/576 | 12/576 | 14/576 |

The decision takes the median of within-round changes from the mean
of paired stock launches. Paced CPU fell 0.35% and end PSS fell 3.73%.
CPU including setup fell 2.70% and empty PSS fell 3.66%. The two stock
launches in a round differed by up to 23.37% on paced CPU and 25.55% on
end PSS. The driver also ran late less often for reload. These observations
cannot establish a speedup or attribute the scheduled p99 difference to
the server.

Two separate Native AOT probes counted 408.89 and 411.81 B/paced GET
for reload against 409.92 and 410.03 for stock. The consistent additional
allocation from the first trial did not recur. Collected heap with
open peers measured 3.067 and 3.042 MiB against 3.031 and 3.020.
Both pairs use fresh controls. Comparing the two candidates directly
would require running them against one another.

[Reproduce the measurements](../commands.md#reload-the-transport-after-the-await)
or inspect the [managed checks](../verification.md). The next experiment
should keep one common readiness await for the two stream types, then
check the suspended frame size before another paced trial.
