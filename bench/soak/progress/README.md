# Did every steady client finish a request?

[The release rule](../../../docs/READINESS.md#production-exit-criteria)
requires progress by each client. The driver already counted checked
replies by steady client. Until [#397](https://github.com/davidfowl/wirelab/issues/397)
it enforced this rule only with `--resources`. Nightly CI omitted that flag.

[The offline test](../test_nightly.py) changes just period 9 of 20.
Each case reports 208 successes including eight burst uploads, and eight
refusals. Each writes all 20 rows with the same columns.

| Steady client replies in period 9 | Before | Now |
|---|---|---|
| Twenty clients complete ten each | Pass | Pass |
| Eighteen complete ten, one completes twenty, one reports zero | Pass | Fail |
| Eighteen complete ten, one completes twenty, one result is missing | Pass | Fail |

A client may reconnect. A success proves neither continuous progress on a
particular socket nor completion before the nominal end of the period.
Outstanding requests can finish during cleanup. The driver checks small
GET latency separately against two seconds.

## Native rehearsal

**Exit 1.** All steady clients made progress. All six [periods](periods.csv)
returned the full 32 MiB upload budget with zero traffic errors. All
three servers stopped cleanly and stayed under their peak memory ceilings.
Two exceeded the 10% quiet RSS growth limit.

| Server | Served | Fewest successes by any steady client in a period | Slowest small GET | Quiet RSS in MiB | Growth |
|---|---:|---:|---:|---:|---:|
| C# .NET 11 | 37,650 | 505 | 1,700 ms | 62.17 → 86.67 | **39.41%** |
| Blood | 50,835 | 1,221 | 291 ms | 24.38 → 25.83 | 5.96% |
| Native Rattle | 71,294 | 1,464 | 390 ms | 34.12 → 40.30 | **18.11%** |

One process per server, two five-second arrival periods, no discarded
warmup. C# forces a collection before each quiet RSS reading. The CSV
also records the earlier RSS, active wall time, and separate driver and
server CPU times. Two early samples cannot distinguish a rising baseline
from startup costs. Keep both failures. These shared-host observations
do not qualify a deployment or establish a speed ranking.

## Repeat

Use [the pinned tools](../../../docs/guide.md) on Linux. From the repository root run

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
dotnet build bench/soak/csharp -c Release -p:UseAppHost=false
(cd bench/soak/blood && blood build -o soak)
(cd src/rattle && bazel build --lockfile_mode=error --remote_download_outputs=all :soak)
python -B -m unittest bench.soak.test_nightly bench.soak.rattle.test_adapter
python -B -m bench.soak.rattle.routes
python -B -m bench.soak.run --servers 'C#' Blood Rattle --periods 2 --seconds 5 --resources --csv periods.csv
```

The [binaries](SHA256SUMS) used server sources at
[fc715deb](https://github.com/davidfowl/wirelab/tree/fc715deb), Linux 6.18.64
x86-64, a shared four-CPU quota, SDK 11.0.101 and Blood 0.0.19. The
recorded Rattle build replayed cached Bazel actions for the public library
and soak executable with the pinned compiler and previously built
dependencies. The target declarations, dependency sources and adapter
matched the cached inputs. The binary matched its verdict. The command
above uses Bazel directly. This run did not bootstrap the compiler.
