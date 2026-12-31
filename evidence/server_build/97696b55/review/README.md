[Server RC8](../) · [Reproducibility #11](https://github.com/davidfowl/wirelab/issues/11)

# Did admission and progress reproduce on the archived servers?

**All 42 selected schedules passed.** On 31 December 2026 Codex
reviewer `reproduce24` ran the first copy of each [RC8 kit](../archives.csv)
on private Linux loopback. The six commands exited zero with empty
stderr. The [ordered results](results.jsonl) matched the two hosted
reports for each language.

| Adapter | Admission | Pressure | Pressure slots |
|---|---:|---:|---:|
| C# .NET 11 | 4/4 | 10/10 | 128 |
| Blood | 4/4 | 10/10 | 8 |
| Native Rattle | 4/4 | 10/10 | 8 |

Admission covers overlapping uploads, producers, abort and release.
The pressure check fills every slot, checks that another client makes
progress beside a paused writer and exercises recovery on resume and
disconnect. The adapters use different limits. These short schedules
cannot establish sustained performance on the [64-slot origin](../../../../bench/soak/origin/).

## What did we compare?

- **Records.** In each of the six archived `server-report.json` files,
  all 20 input digests matched the pinned conformance tree. Each
  report matched 44 ordered case IDs across six server profiles and
  the commands for those profiles and two probes. It counted 3,908
  schedules and marked 18 other modes untested. Only the two profiles
  above ran again here.
- **Controls.** The comparison rejected changing the C# slot count
  to 64, dropping a Blood admission case or replacing Rattle’s
  pressure command with the C# command.
- **Scope.** This review checks distributed programs. It leaves
  clean builds, strict verification and the other [release decisions](../../../../docs/READINESS.md#production-exit-criteria)
  to their respective checks.

## Repeat the six commands

Use [harness a816f107](https://github.com/davidfowl/wirelab/tree/a816f1076eda5cd9eb08913fad7479a45e7318cf)
with Python 3.12.14 and .NET 11.0.1. Set `DOTNET_PROCESSOR_COUNT=2`.
Verify each candidate ZIP using [download.verified_builds](../../download.py)
with revision `97696b5577fd0298012d3521e4e7ba100a55830c` and its
[published hash](../archives.csv). In each first root, populate
`conformance/` with all 60 files from that revision. Compare the
relevant [26 checksums across the three kits](SHA256SUMS) before and
after running the two commands for that adapter.

Run each recorded `command` as an argument list from its first root.
Prefix it with `python3 -B /path/to/tools/netns.py taskset -c 0,1`
or run the entire sequence inside the same isolated namespace.
Keep `{port}` literal. Compare each stdout line as a JSON object,
in order, with the corresponding `results` array.
