[Small origin behind nginx](../) / [#483](https://github.com/davidfowl/wirelab/issues/483)

# Does 64 mean the same thing on each origin?

**64 admitted connections.** The [C# app](../../csharp/Program.cs)
takes a connection limit as its second argument. On [Blood](../../blood/main.blood)
and [native Rattle](../../../../src/rattle/checks/soak.rs) that argument
counts workers. The [nginx workload](../proxied.py) now supplies a fourth
argument to both native apps. Direct and nightly runs still use three
arguments and keep the old defaults.

## What did the waiting GET see?

Directly connect to each origin. Wait for a 100 on every eight-byte
upload and withhold each body. With a spare slot the GET must finish
before any body is sent. With all slots occupied it must send no data
or EOF for 250 ms. Send one body. Verify both responses including EOF
before releasing the other uploads. Check every checksum, the final
32 MiB of credit and graceful shutdown.

| [First check](first.jsonl) | 8 of 9 slots | 8 of 8 | 64 of 64 |
|---|---:|---:|---:|
| C# | 23.71 ms | 23.48 ms | **1,431.28 ms** |
| Blood | 0.57 ms | 4.97 ms | 5.25 ms |
| Native Rattle | 0.93 ms | 1.43 ms | 1.43 ms |

The [first driver](https://github.com/davidfowl/wirelab/commit/2c3725c2e42d69ce6b7e58ce68891c760731d0cd)
timed from sending the GET with a spare slot or sending the first body
when full. It read the upload reply before checking the waiting GET.
**C# missed the one-second limit at 64.** All 64 uploads finished and
credit returned. The timing assertion skipped the shutdown check, so
`drained: false` here means unobserved. The other eight checks passed.

| [Concurrent reads at 64](concurrent.jsonl) | First upload checked | GET checked | Dial to GET including quiet interval |
|---|---:|---:|---:|
| C# | 31.21 ms | 34.73 ms | 287.94 ms |
| Blood | 11.40 ms | 12.91 ms | 264.83 ms |
| Native Rattle | 0.98 ms | 1.28 ms | 252.50 ms |

The [second driver](https://github.com/davidfowl/wirelab/commit/16bf7f47da90e7fd0c95dd316c5d4b6bb520f0c1)
observed each reply independently from the start of the release step.
It scored both the later completion and the whole dial-to-GET interval
after shutdown. All three drained. This single diagnostic cannot explain
the first delay. Keep that miss for the candidate check under [#9](https://github.com/davidfowl/wirelab/issues/9).
Neither client clock identifies the instant a server freed its slot.
The [queue model](../../../../spec/vigil/queue_capacity.vigil) checks
[ordering and progress](../../../../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full)
on finite schedules. These times are observations outside the model.

## Repeat on the next candidate

Build the [load apps](../../progress/#repeat) at the same revision as
the libraries. Record their digests and runtime settings. The standard
command runs the spare control and both full checks with concurrent reads.

```sh
source env.sh
for server in 'C#' Blood Rattle; do
  python3 -B tools/netns.py python3 -B -m bench.soak.origin.slots "$server"
done
python3 -B -m unittest bench.soak.origin.test_slots
vigil/bin/vigil check spec/vigil/queue_capacity.vigil
```

**Local controls, 30 December 2026.** [Application hashes](SHA256SUMS)
matched before and after. C# used the unchanged b0365fd0 assemblies on
.NET 11.0.1 with `DOTNET_PROCESSOR_COUNT=2`. Blood 0.0.19 built the
updated app. Native Rattle 3237c149 rebuilt the library and app using
cached dependency outputs and recorded compiler actions after the clean
Bazel attempts ran out of space. Its executable matched the verdict.
All three also passed the [original route check](../../rattle/routes.py)
with three arguments. These are single runs on private loopback without
nginx, resource isolation or paired release builds. No speed ranking or
release decision follows.
