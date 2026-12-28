# Does a longer warmup explain the Blood and C# ranking?

[#360](https://github.com/davidfowl/wirelab/issues/360) follows
[#295](https://github.com/davidfowl/wirelab/issues/295). **Keep the
500,000 GET warmup. Report compilation separately when it matters.**
At this revision the longer warmup reduced C# CPU in five of six
pairs. Neither warmup produced a consistent throughput winner. Blood
used less process memory in all twelve comparisons.

## Fixed builds from the original revision

The [published series](../../scale/main-bd5c8d55.csv) had Blood behind
regular C# on throughput in all five rounds with 1,000 open sockets,
despite lower server CPU. The two later [e5ca4181](../../scale/main-e5ca4181.csv)
and [33f09d0b](../../scale/main-33f09d0b.csv) series had Blood ahead on
both measures in all ten rounds. Those later servers also retired each
connection after 1,000 requests instead of 100. Neither series isolates
the warmup.

We used the same [bd5c8d55](https://github.com/davidfowl/wirelab/tree/bd5c8d552aa2fb3dab9aadfda16d5c63dfbe01f5)
binaries for both warmups. The original [Blood](https://github.com/davidfowl/wirelab/blob/bd5c8d55/src/blood/limits.blood#L4)
and [C#](https://github.com/davidfowl/wirelab/blob/bd5c8d55/src/csharp/ServerOptions.cs#L115)
limits stayed at 100. [Four senders](../../scale/main.go) rotate through
1,000 open connections, taking the longest-idle socket next. Each waits
for the three-byte reply before sending its next GET. A longer wait can lower throughput
even when the server uses less CPU. For a burst of simultaneous requests
use the [active-client series](../../scale/active/) separately.

Six rounds launched each combination once in a fresh process, with
each ordering reversed in the following round. The [timing records](timing.jsonl)
cover 40,000 checked replies per launch, 960,000 timed replies overall.
All medians below use all six trials per combination. Replacement counts
cover the timed window. They can change with the warmup even at a fixed
limit because the connections enter the window at different ages.

| Server | Warmup | GET/s | CPU µs/GET | p50 µs | p99 µs | End PSS KiB | Replacements |
|---|---:|---:|---:|---:|---:|---:|---:|
| Blood | 200k | 51,502.5 | 13.18 | 52.65 | 456.75 | 2,381 | 14.5 |
| C# | 200k | 49,989 | 16.06 | 53.50 | 460.95 | 79,415 | 12.5 |
| Blood | 500k | 52,128 | 13.105 | 53.05 | 451.25 | 2,382 | 29 |
| C# | 500k | 49,936.5 | 13.855 | 54.10 | 491.20 | 82,173.5 | 17.5 |

Calculate percentage changes **within each round**, then take the median.
The ratio of the two medians above may differ.

* Blood served 4.2% more GETs at 200k and 4.5% more at 500k. It led
  three times and four times respectively. The 500k differences ranged
  from −7.2% to +41.5%. The median CPU difference narrowed from −18.0%
  to −5.8%. At 500k the p99 difference ranged from −58.5% to +11.3%.
* Within C#, going from 200k to 500k changed paired CPU by −13.9%
  and throughput by +1.0%. Two 200k launches exceeded 33 µs per GET.
  The highest 500k launch used 16.35 µs. C# p99 changes ranged from
  −22.2% to +139.5%. For Blood, paired CPU changed
  by −2.2% and throughput by +2.6%.
* CPU covers all server threads. End PSS measures the process with a
  proportional share of shared pages. It excludes kernel socket memory.
  It cannot distinguish pooled buffers, managed objects and runtime pages
  or measure allocation per request. See the [footprint work](../../deployment/footprint/).

## Did .NET finish compiling?

No launch in the [separate diagnostic](jit.jsonl) had a quiet measured
window. The [startup hook](../jit_quiet/Hook.cs.in) sampled JitInfo after
the Go client signaled ready and again after the result arrived. The
bracket includes signaling overhead. These six launches checked another
240,000 timed GETs. No timing row above used the hook.

| Warmup | Methods compiled, in pair order | Reported compilation ms |
|---|---|---|
| 200k | 72, 9, 6 | 96.25, 7.08, 8.42 |
| 500k | 6, 12, 53 | 4.56, 31.81, 80.44 |

The observer thread reported zero new methods in all six brackets.
A deliberately deferred method after each bracket increased the local
and process counters in every launch. Reported compilation can include
work begun earlier. We cannot subtract it from process CPU or assign
it to a particular request. In particular, these are different processes
from the two expensive 200k launches. A follow-up should identify which
methods finish compiling during the remaining 500k windows.

## Reproduce

From the report checkout on Linux x86-64, replay the original records
and the three historical series without starting a server.

```sh
source env.sh
m=bench.csharp.warm_pairs
d=bench/csharp/warm_pairs
python -B -m unittest "$m.test_report" "$m.test_jit"
python -B -m "$m.report"
python -B -m "$m.jit" --replay "$d/jit.jsonl"
```

The host had a four-CPU quota, shared with the client. The tools were
Blood 0.0.19 (5e13f0cd), .NET SDK 11.0.101, runtime 11.0.1 and Go 1.27.5.
Use a fresh directory and unused loopback ports. Run one series at a time.
Use the same shell and report checkout as in the replay commands.
The two drivers record file hashes so a replacement between trials is
detectable. Rebuild paths may affect hashes. The records describe these
executables and host, with no claim of independent binary reproduction.

```sh
export DOTNET_gcServer=1 DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
root="$out/stores"
mkdir "$root"
git archive bd5c8d55 | tar -xC "$root"
(
  cd "$root"
  dotnet build comparison/boundary/csharp -c Release -p:UseSharedCompilation=false
  (cd comparison/boundary/blood && blood build -o store)
  go build -o load bench/scale/main.go
)
dotnet build bench/csharp/jit_quiet/Hook.csproj -c Release --disable-build-servers --artifacts-path "$out/hook"
python -B -m "$m.capture" "$root" > "$out/timing.jsonl"
python -B -m "$m.report" "$out/timing.jsonl"
python -B -m "$m.jit" "$root" "$out/hook/bin/Hook/release/Hook.dll" > "$out/jit.jsonl"
python -B -m "$m.jit" --replay "$out/jit.jsonl"
```
