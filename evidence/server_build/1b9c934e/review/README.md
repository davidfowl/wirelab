[Server RC6](../) / [Reproducibility #11](https://github.com/davidfowl/wirelab/issues/11) / [Review #499](https://github.com/davidfowl/wirelab/issues/499)

# Can we release server RC6?

**Hold.** On 31 December 2026 three Codex reviewers checked
[RC6](https://github.com/davidfowl/wirelab/tree/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7)
against [the published record](https://github.com/davidfowl/wirelab/tree/4a0cf7d7449e7f01f4c1d9fdcbdc24bb0fc47477/evidence/server_build/1b9c934e).
The archives and coverage counts agree. All 42 selected schedules
passed independently. The full native verification ran in three
parts. An uninterrupted run on one clean host remains open.

The [release decision](../../../../docs/READINESS.md#production-exit-criteria)
also needs the input and proxy contract, review of proof assumptions,
[Blood teardown](https://github.com/davidfowl/wirelab/issues/436),
sustained resource and service measurements, and an approved
[rollback pair and supervisor](../drain/). Keep the first
[C# waiter miss](../../../../bench/soak/origin/slots/) in the record.
Repeating the 42 checks cannot resolve these items.

## What ran independently?

Codex `rc6_reproduce` used the first build from each of the three
[original candidate archives](../archives.csv), one attempt per
command. All six commands exited zero with empty stderr. Codex
`root` matched the [commands and ordered results](results.jsonl)
to **both** build reports per language and checked all 26 [file
digests](SHA256SUMS). Changing the slot count, substituting a C# row
for Rattle or dropping an admission case failed that comparison.

| Server | Admission | Pressure | Configured pressure slots |
|---|---:|---:|---:|
| C# .NET 11 | 4/4 | 10/10 | 128 |
| Blood | 4/4 | 10/10 | 8 |
| Native Rattle | 4/4 | 10/10 | 8 |

The checks exercise overlapping work, producer abort and release,
progress beside paused writers and recovery. Different slot counts
preclude a speed comparison. Short checks cannot bound memory or
waiting time under sustained traffic.

To reproduce, extract `conformance/` from RC6 into a fresh directory.
The reviewer checked all 60 files against Git. From the harness at
`4a0cf7d7`, use [download.verify](../../download.py) with the three
candidate ZIP hashes and the full RC6 revision. Stage the first roots
together. Check `sha256sum -c` against the absolute path to this
manifest before and after running the six recorded argument lists.
The manifest covers 16 program and supporting files, two separate
Rattle verdicts and eight kit inputs. Keep `{port}` literal.
Use Python 3.12.14 and .NET 11.0.1 with `DOTNET_PROCESSOR_COUNT=2`
on private Linux loopback, prefixing the commands with
`python3 -B /path/to/tools/netns.py taskset -c 0,1`.

## What did the six original reports cover?

Codex `rc6_counts` independently checked each ZIP against its GitHub
digest. In each of the six reports, the 20 input digests matched the
pinned kit. The adapter commands, slot counts and 44 case results
matched the selected profiles. Each report had eight passing rows
and 18 untested rows covering five client profiles, 11 client probes
and two controlled read modes outside this server run.

| Per build | Schedules |
|---|---:|
| Server, storage, streaming | 297 + 28 + 11 |
| Admission, pressure, shutdown | 4 + 10 + 24 |
| Request body | 48 |
| Server handoff | 3,486 |
| **Total** | **3,908** |

The 23,448 executions repeat the same schedule set across three
languages and two build directories. Even within one report, the
[handoff generator](https://github.com/davidfowl/wirelab/blob/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7/conformance/server_handoff.py)
produces 3,272 distinct combinations of mode, width and data. The
reviewer independently enumerated 1,206 prefix and outcome cases,
28 paired policy inputs, 288 decisions and 1,964 field placements.
The count includes repeated prefixes.

## Would a single hosted job fit?

**Unlikely.** The [workflow](https://github.com/davidfowl/wirelab/blob/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7/.github/workflows/full-verify.yml)
allows 355 minutes per job. The estimated serial time is **469 minutes**
before tool installation. This is a capacity estimate from the
[successful split run](https://github.com/davidfowl/wirelab/actions/runs/52798558364).
No serial run took place.

| Strict job | Assigned checks | Assigned seconds | Common seconds |
|---|---:|---:|---:|
| 1 | 44 | 6,272 | 7,534 |
| 2 | 43 | 9,792 | 8,055 |
| 3 | 43 | 4,528 | 7,452 |

Codex `rc5_pin_review` verified the [strict receipts](../strict.json)
against the original splitter. Codex `root` independently matched the
698 top-level Bash trace entries per job by position. Each of the 130
assigned commands ran once, with two placeholders on the other hosts.
For each entry, measure seconds until the next `++ HH:MM:SS` entry.
Exclude placeholders. Add the 20,592 assigned seconds to one copy of
common work. The three choices give 28,044 to 28,647 seconds.
This omits the final Lean command's duration, setup and upload.
Timestamps have one-second resolution. Hosts and caches can differ.

Keep the strict split for hosted checks. For the outstanding
single-machine decision, use a fresh Linux x86-64 host with time
beyond the estimate, the [pinned tools](../../../../docs/guide.md#toolchains)
and a clean checkout of RC6. Run `./verify.sh native` once from start
to finish. Record the revision, environment, compiler hash, command,
first failure or clean exit and elapsed time. The [second clean
build](../rebuild/) verified reproducibility separately.
