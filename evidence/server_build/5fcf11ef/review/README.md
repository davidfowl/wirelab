[RC9](../) · [Commands and ordered results](results.jsonl) · [File hashes](SHA256SUMS)

# Could another reviewer run the archived programs?

On 31 December 2026 Codex reviewer `rc9_execution` reproduced all
42 selected schedules on the first C#, Blood and native Rattle builds of
`5fcf11ef45df59f7a0766c916a72c66eeee419c3`. Each command exited zero
with empty stderr. Its ordered results matched both hosted reports.

| Adapter | Admission | Pressure | Slots in pressure test |
|---|---:|---:|---:|
| C# .NET 11 | 4/4 | 10/10 | 128 |
| Blood | 4/4 | 10/10 | 8 |
| Native Rattle | 4/4 | 10/10 | 8 |

The reviewer checked the [original ZIPs](../archives.csv), 60 frozen
conformance files and the tested program hashes. The offline checks
matched 20 input digests and 44 case IDs per report. Changing the
pressure slot count, dropping an admission case or substituting the
wrong pressure executable was detected.
The subset includes overlap, producer abort, competing progress
and recovery. No adapter used the 64-slot origin configuration.

Use the [private loopback procedure](../../97696b55/review/#repeat-the-six-commands)
with these hashes, the RC9 revision and harness `a2a4e8e5`. The first
four commands ran on CPUs 0–1 with Python 3.12.14 and .NET 11.0.1.
The two Rattle commands ran on CPU 2 at `d606ea66` with unchanged
observer code. The six results matched the RC8 records byte for byte.
The [26 input hashes](SHA256SUMS) identify the programs and inputs used here.
