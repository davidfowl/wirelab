[RC3](../) / [Independent replay #459](https://github.com/davidfowl/wirelab/issues/459)

# Did a second reviewer get the same result?

**Yes, on all 42 selected schedules. Hold release.** On 30 December
2026 Codex reviewer `rc3_reproduce` used a fresh copy of the 36afed90
test kit and the first set of programs from each archive recorded at
[ce06d493](https://github.com/davidfowl/wirelab/tree/ce06d493/evidence/server_build/36afed90).
Each command ran once on private loopback with a successful exit and
empty stderr. The reviewer used Linux x86-64, Python 3.12.14 and .NET
11.0.1. This was a separate execution of the archived binaries on the
same review host. It adds no new build or protocol coverage.

| Server | Admission | Pressure | Configured pressure slots |
|---|---:|---:|---:|
| C# | 4/4 | 10/10 | 128 |
| Blood | 4/4 | 10/10 | 8 |
| Native Rattle | 4/4 | 10/10 | 8 |

The [27 hashes](SHA256SUMS) matched before and after. They cover 18
program files including verdicts, eight kit files and the namespace
launcher. The [observations](results.jsonl) are byte-identical to RC2's
because the commands and case outcomes agree. Use the hashes to tell
the builds apart.

Codex `root` compared the six records to both sets of archived reports.
The selected profiles agreed exactly. The full reports differed in
shutdown observations, which this review did not replay. The comparison
rejected changing the C# slot count to eight, replacing Rattle admission
with a duplicate C# record and dropping the Blood release case.

Accept the reproduction. The [Rattle rollback miss](../rollback/),
[strict verification](https://github.com/davidfowl/wirelab/actions/runs/52682949248)
and other [release gates](../../../../docs/READINESS.md#production-exit-criteria)
need their own dispositions. Repeating this selection cannot settle them.

## Why these cases?

Use the [same selection as RC2](../../75667cb5/review/). The four
admission cases ask when an upload can get 100 Continue and when a
writer, a failed producer or an incomplete request gives back capacity.
The pressure check fills every slot. A small request on another slot
must progress beside a paused writer. A new connection has to wait
until there is room.

The [observer](https://github.com/davidfowl/wirelab/blob/36afed90/conformance/run.py#L394-L446)
tries resuming and disconnecting one writer. With two writers it tries
each release order and each combination of those outcomes. That gives
2 + 2 × 4 = 10 schedules per server. The report groups them in one
`pressure.progress` row. It cannot show how long an arbitrary queued
client will wait or how much memory a production service will retain.
The slot counts differ, so these checks cannot rank the servers.

## How to reproduce

1. Start with the [three verified archives](../#what-did-we-check-after-download)
   and the [candidate checkout](https://github.com/davidfowl/wirelab/tree/36afed90a746b7d270e275e4166d9ff14231e6fb).
   Use the first root of each archive. Restore execute permission on
   native programs and keep the Rattle verdicts as separate files.
2. From the candidate root, run `source env.sh` and
   `export DOTNET_PROCESSOR_COUNT=2`. Check `sha256sum -c "$review/SHA256SUMS"`
   before and after. Set `review` to this directory's absolute path.
3. Run each argument vector in [results.jsonl](results.jsonl) with
   `python3 -B tools/netns.py` in front. Leave `{port}` literal for
   the observer. Keep the exit code and the ordered JSON lines on stdout.
4. Compare each row with the corresponding profile in both
   `server-report.json` and `longer-right/server-report.json`. Check the
   slot count, executable and arguments, successful exit, case IDs,
   verdicts and schedule counts. Each profile must occur once per server.
