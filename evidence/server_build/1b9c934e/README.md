[Release builds](../) / [Candidate checks #482](https://github.com/davidfowl/wirelab/issues/482)

# Server RC6

**Verification passed. Hold production release.** On 30 December 2026
[1b9c934e](https://github.com/davidfowl/wirelab/tree/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7)
passed all three strict jobs in one attempt. Two builds per language
then passed 3,908 server schedules each. All 18 direct pairing checks
passed both in CI and on private loopback. [The seven release decisions](../../../docs/READINESS.md#production-exit-criteria)
remain open for the small HTTP/1.1 origin behind nginx, with four vCPUs
and 512 MiB per origin. No deployment took place.

## Which checks used the same code?

| Check | Result | Boundary |
|---|---|---|
| [Strict verification](https://github.com/davidfowl/wirelab/actions/runs/52798558364) | [All three scripts](strict.json) exited zero with `keep_going=false`. | Three clean runners divided the commands. [A serial run would likely exceed the hosted time limit](review/#would-a-single-hosted-job-fit). |
| [Independent review](review/) | All 42 admission and pressure schedules passed on the retained first builds. | Hold. [#11](https://github.com/davidfowl/wirelab/issues/11) still requires one uninterrupted run on a clean host. |
| [Paired builds](https://github.com/davidfowl/wirelab/actions/runs/52852305253) | The two output sets matched within each language. [C#](dotnet.json), [Blood](blood.json) and [native Rattle](rattle.json) have the file hashes and suite inputs. | A [fresh hosted rebuild](rebuild/) matched all 78 program and supporting file copies. Independent release approval remains open. |
| [Compiled checks](https://github.com/davidfowl/wirelab/actions/runs/52852305253/job/163639016735) | Lean checked EOFIL, HeadEOF and WriterIL against the retained C# library. Each Rattle server and load executable matched its separate verdict file. | [What those checks cover](../#which-library-did-lean-check). No claim about every path through the optimizer, runtime or kernel. |
| [Pairings](pairs.json) | Streaming echo and upload trailers passed on every combination of the three libraries. The local and hosted reports were byte-identical. | First build of each library. The full reference and intermediary matrix remains open under [#8](https://github.com/davidfowl/wirelab/issues/8). |
| [Reference servers and nginx](interop/) | All 595 store cases and 12 direct duplex exchanges passed. | Six fixed-length uploads passed through nginx. All six that required a request trailer failed the body check. |
| [Two nginx workers](interop/#what-happens-to-request-57) | Each origin completed 56 uploads. nginx refused the next GET locally, then admitted a fresh GET after one release. | One short check per load app. Sustained overload remains open. |
| [Shared limit across reload](reload/) | Each replacement admitted upload 56, served a fresh GET after one release and recovered its upload credit. nginx refused GET 57 locally. | Two processes of the same RC6 build. Cross-version rollback under pressure remains open. |
| [Protocol handoff](interop/#when-can-an-upgraded-client-stop-sending) | All 33 CONNECT expectations and 54 counted echoes matched. | Closing the sending side early cut short 16 of 18 nginx echoes. These routes use separate configurations. |
| [Blocked response writers](producers/) | All 16 producers refused both retries. Both replacement requests entered in each timeout run. | Four hosts, two workers each. The new C# test host loaded the archived library. Blood still closes normally under [#436](https://github.com/davidfowl/wirelab/issues/436). |

The source of all three servers matches [RC5](../e204023f/).
[#491](https://github.com/davidfowl/wirelab/issues/491) repaired the
admission replay. [#492](https://github.com/davidfowl/wirelab/issues/492)
made the fake peer consume buffered input. All runners passed both
unit commands. Part 2 passed the [revised memory check](../../../bench/soak/#what-does-the-short-leak-check-catch)
and the remaining commands. The original two RSS misses on 44490cc5
are still unexplained. The two clean controls passed and all four
deliberate leaks were detected on RC6.

Each server report covers 297 general, 28 storage, 11 streaming,
4 admission, 10 pressure, 24 shutdown, 48 request body and 3,486
handoff schedules. The 23,448 results across six builds repeat the
same 3,908 schedules. They do not settle the [origin's RFC exceptions](../b0365fd0/#which-rfc-choices-matter-behind-nginx)
or replace the proof review in [#7](https://github.com/davidfowl/wirelab/issues/7).

## When did the next request finish?

The [nine hosted checkpoints](../../../tests/server/admission/qualification/aggregate.py)
exercised the first adapter of each build pair under a 512-descriptor
limit. The free upload credit on each server followed the same sequence of
`8, 0, 2, 1, 0, 3, 6, 8, 8` bytes. The highest observed memory includes
samples taken while connections settled.

| First adapter | Peak observed, KiB | Test ceiling, MiB | Most descriptors at a checkpoint |
|---|---:|---:|---:|
| [C#](limits/dotnet.json) | 44,912 | 128 | 61 |
| [Blood](limits/blood.json) | 11,008 | 48 | 33 |
| [Native Rattle](limits/rattle.json) | 5,812 | 48 | 26 |

We then used the first of each pair of verified **load apps** on
private loopback. [All nine checks](load/slots.jsonl) passed with fixed
admission. We tried eight uploads with nine slots, then eight of eight
and 64 of 64. Every upload finished, all 32 MiB of credit returned and
every process drained. When full, the waiting GET had to stay quiet
for 250 ms before we sent the first upload body. We read both replies
concurrently. Both clocks had to stay below one second.

| At 64 of 64 | First upload from release, ms | GET from release, ms | GET from dial, ms |
|---|---:|---:|---:|
| [C#](load/dotnet.json) | 20.51 | 22.18 | 273.35 |
| [Blood](load/blood.json) | 0.95 | 1.69 | 252.88 |
| [Native Rattle](load/rattle.json) | 0.41 | 1.02 | 252.21 |

Release here means the driver began sending a body. Neither clock
identifies the instant a slot became free. Keep the original
[1,431.28 ms C# miss](../../../bench/soak/origin/slots/) and the
[missed scheduled offers](../../../bench/soak/origin/) visible.
One short run per setting cannot characterize tails or prove aggregate
memory bounds. [#436](https://github.com/davidfowl/wirelab/issues/436)
still blocks Blood teardown. The [hosted comparisons](../../../bench/scale/#all-servers-at-1b9c934e-the-sixth-release-candidate)
use a different workload from [#9](https://github.com/davidfowl/wirelab/issues/9).
Confirm service budgets before sustained qualification.

## Can we identify the load app before a timed trial?

[Offline inspection](../#which-build-did-the-trial-use) matched both
build roots of all three [original load ZIPs](archives.csv) on 31
December 2026. The driver checked the 64-slot arguments, six files per
C# root, one per Blood root and two per native Rattle root. The local
nginx executable matched the [comparison record](interop/SHA256SUMS).
The paced template matched the candidate commit.

All three [rebuild ZIPs](rebuild/archives.csv) were rejected when supplied
as the originals. Their program bytes match, but their archives and
workflow revisions differ. All three first-root plans were also rejected
when the reviewer selected the second root. [Simulated capture](../test_trial.py)
with a failed post-drain file check left no candidate identity for replay.
No workload ran for [#501](https://github.com/davidfowl/wirelab/issues/501).
The earlier missed offers remain open.

A cross-version test needs another build at the same limits. RC4
predates the [64-slot option](../../../bench/soak/origin/slots/) on
Blood and Rattle. Their three-argument load apps allowed 512 connections
with 64 workers. [RC5](../e204023f/) stopped before paired builds.

## Did nginx stop forwarding after an outage?

[Yes on all three examples](rollback.jsonl). The driver stopped each
origin after 2,000 healthy GETs. nginx masked one upstream failure per
origin. All 12,356 client responses carried the expected 200 and body.
After cutoff, 76 of 6,000 GETs were selected for forwarding. None went
upstream. A successful response alone would not establish that.

| First example | Forwarded while healthy | GETs during outage | Selected after cutoff | First failed GET start to observed cutoff, ms |
|---|---:|---:|---:|---:|
| C# | 21 | 91 | 29 | 4.38 |
| Blood | 26 | 176 | 23 | 5.41 |
| Native Rattle | 18 | 89 | 24 | 6.88 |

This one-percent sample used nginx 1.31.12 on a read-only route with
a static fallback. [#10](https://github.com/davidfowl/wirelab/issues/10)
still needs an approved rollback version, in-flight effects and
resource measurements during overlap under the intended supervisor.
The earlier [two-worker rehearsal](../../../bench/rollout/receipts/reload/workers/)
used different applications.

## Could both versions finish work during a direct handoff?

[All six handoffs](drain/) between RC6 and the held RC4 control
finished an upload and two delayed 16 MiB replies on the original
connections. Both processes restarted. Each run deliberately observed
one refused connection before the new bind. This rules out a bare
port rebind where the service must keep accepting new connections.
The Blood executables were identical. The intended supervisor and
approved rollback pair remain open.

## How can a reviewer check the record?

[Archive IDs, sizes and SHA-256 values](archives.csv) bind both runs,
each on attempt 1. Codex reviewer `rc5_pin_review` independently
checked the three strict ZIPs and ten build ZIPs against GitHub,
regenerated the strict scripts, checked both roots and all six reports,
matched eight Rattle verdicts and checked the load, limit and pairing
records. That review was offline. The reviewer did not execute downloaded
programs. A [second set of hosted runners](rebuild/) then rebuilt the
same revision against the published records. The [subsequent review](review/)
reproduced a subset on private loopback. The full strict suite still ran
only in the original three parts.

The strict runners used Python 3.12.3, .NET SDK 11.0.101 and runtime
11.0.1, Blood 0.0.19, Lean 4.19.0, rustc 1.100.1, Go 1.26.11, Node
24.24.0 and CBMC 5.95.1. The Rattle compiler digest is in
[strict.json](strict.json). Use the [tool pins](https://github.com/davidfowl/wirelab/blob/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7/scripts/setup-toolchains.sh)
and the package lists inside the candidate archives.

1. Use the [strict reader](../#did-the-three-machines-verify-the-same-revision)
   **from the RC6 checkout**. The splitter changed afterward. Use
   `1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7` for both revision and
   workflow, run 52798558364, attempt 1 and the three digests in part order.
2. For [candidate checks](../#what-should-a-reviewer-download) and
   [load checks](../#check-a-load-zip-offline) use that source revision and
   [harness 494f985d](https://github.com/davidfowl/wirelab/tree/494f985dfe733d4949db26b5a792868be360a68f).
   Compare the stored records byte for byte. The original candidate
   JSON is an input to the corresponding load check.
3. For the [direct pairs](../#can-each-client-reuse-a-connection-to-each-server),
   [slot checks](../../../bench/soak/origin/slots/#repeat-on-the-next-candidate)
   and [fallback](../36afed90/rollback/#reproduce), use the first verified
   files from those ZIPs on private loopback. We used Linux x86-64,
   Python 3.12.14, .NET 11.0.1, two CPUs and the same 494f985d harness.
   Set `bench.soak.run.SERVERS` to the extracted load app commands before
   calling `slots.exercise`. The example and nginx hashes in the first
   rollback row matched before and after the rehearsal.

Replay saved pair and limit results without opening sockets from the
repository root containing this record.

```sh
set -e
root=evidence/server_build/1b9c934e
revision=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
python3 -B -m evidence.server_build.pairs --revision "$revision" \
  --records "$root" --output "$root/pairs.json"
for lang in dotnet blood rattle; do
  python3 -B -m evidence.server_build.limits --language "$lang" \
    --revision "$revision" --root "$root" --replay "$root/limits/$lang.json"
done
```
