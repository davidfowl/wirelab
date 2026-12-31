[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../5fcf11ef/)

# Server RC10

**Hold at 4/7 for C# including one accepted exception.** Freeze [b9923a213f3c5b19a75e137ca252a088fd195573](https://github.com/davidfowl/wirelab/tree/b9923a213f3c5b19a75e137ca252a088fd195573)
for the C# .NET 11.0.1 JIT [private origin](../../../bench/soak/origin/#private-origin-contract).
Keep four vCPUs, 512 MiB, no swap, a 96 MiB managed heap and 32 MiB
of upload credit. nginx 1.31.12 admits 56 requests against 64 origin
slots. Keep the default array pool and [release limits](../../../bench/soak/origin/#release-limits).
For resource and subsequent service checks use [probe 65a22762](resources/writer/measured.json).
It has the same library and symbols. The short rollout checks below
used the original probe and do not qualify this replacement for rollout.

[Strict verification](https://github.com/davidfowl/wirelab/actions/runs/52970586029) · [Paired builds](https://github.com/davidfowl/wirelab/actions/runs/52970585990) · [Fresh rebuild](https://github.com/davidfowl/wirelab/actions/runs/52970640822)

## What changed since RC9?

**The Blood observer changed.** [RC9 stopped](../5fcf11ef/#why-did-the-blood-proof-check-stop)
on a producer that saved a decision before branching. The
[revised check](../../../tests/server/duplex/) passed the same local
export and a fresh one. Lean checked the unchanged decision. All 16
altered cases failed as expected. The observer controls now run before
the compiled check in every strict job.

Codex reviewers `review24` and `rc9_execution` independently matched
all 218 C#, 264 Blood and 202 Rattle input entries to RC9. Each count
includes the same 60 conformance files. Keep the [RFC dispositions](../1b9c934e/#which-requests-can-this-origin-accept),
the [trailer restriction](../5fcf11ef/interop/) and unchanged proof scope.
The C# assemblies include the revision. We checked the new files.

| Decision | What needs to happen on RC10 |
|---|---|
| HTTP behavior · pass | Both builds passed the public profiles and private route checks below. |
| Proof coverage · pass | [Independent review and replay](reader/#independent-decision) connected the field conflict and request size guards to the archived library. All 17 theorem reports matched. The public checks covered 16 records on each build. |
| Interoperability · pass | The private route passed. All six trailer-dependent cases failed outside the contract. |
| Resources · accepted with exception | [Default pool, revised app](resources/#resource-decision-for-the-private-origin). David accepted the measured 3.8% allocation overrun at 100/s. The 200/s resource checks, full-slot waiter and 20 waves passed. |
| Sustained service | Use a [separate driver](../../../bench/soak/origin/split/) for three starts at 100 and 200 offers/s plus stress at 400/s. Require [nginx costs](../../../bench/soak/origin/split/#what-did-nginx-cost) separately. |
| Operations | Both [promotion and rollback runs](rollout/) completed 144,000 scheduled requests each. [All three processes](rollout/#did-every-process-account-for-its-own-traffic) reconciled their counts in the second run. [Controller loss](rollout/#what-survives-loss-of-the-reload-controller) and [cancellation](rollout/#who-owns-an-upload-after-cancellation) passed locally. RC6 and RC9 remain rehearsal partners. Require an approved fallback and the intended supervisor under deployment pressure. |
| Reproducibility | Clean builds agree. [Strict part 1](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279365) failed in a background client during a rustc compatibility test. [Independent review](review/) recommends holding RC10. All 1,527 managed method bodies matched. Require a clean uninterrupted run and review of the remaining results. |

Blood remains in verification for [#436](https://github.com/davidfowl/wirelab/issues/436).
Native Rattle still needs the memory and progress checks at the
declared worker count. Neither inherits the C# decision.

## Did both clean builds agree?

**Yes.** Codex reviewer `review24` independently verified 20 ZIP
identities, sizes and hashes from the [original](archives.csv) and
[repeat](rebuild/archives.csv) runs on eight runners. All 78 kit and
load file copies reproduced across runs. Each of 12 reports matched
20 frozen input hashes and passed 3,908 schedules. All six upload runs
passed nine stages. Timings and memory samples varied.

| Files checked | Same bytes as RC9 | Same bytes on both RC10 runs |
|---|---:|---:|
| [C#](dotnet.json) and [load app](load/dotnet.json) | 18/54 | 54/54 |
| [Blood](blood.json) and [load app](load/blood.json) | 8/8 | 8/8 |
| [Native Rattle](rattle.json) and [load app](load/rattle.json) | 16/16 | 16/16 |

Only C# DLLs and symbols changed from RC9. The reviewer found the
corresponding revision in each DLL. Reuse the [RC9 contract and
64-slot results](../5fcf11ef/#what-passed-on-the-archived-servers)
for the unchanged Blood and Rattle files. Keep their timing results
dated to RC9. The [new listener checks](outcomes/rc10.trace) passed
68 C#, 76 Blood and 159 native Rattle exchange schedules. Vigil
matched all nine observations on the three archived adapters.

## What did a second reviewer run?

On 31 December 2026 Codex `rc9_execution` reproduced all [42
schedules](review/results.jsonl) on the first archived copy of each
server. Each ran four admission and ten pressure schedules. All six
commands exited zero with empty stderr. Their results matched both
hosted reports and the RC9 observations. The reviewer checked all
[26 input hashes](review/SHA256SUMS) before and after execution.
A changed slot count, missing case and wrong program were each rejected.

Use the [loopback procedure](../97696b55/review/#repeat-the-six-commands)
with RC10 and observer `e2a0cda3`, Python 3.12.14 and .NET 11.0.1.
The reviewer used CPUs 0–1 for all six commands. Pressure used 128
slots for C# and eight each for Blood and Rattle. The [64-slot
waiter](resources/) runs on the archived load application with its own limits.

## What passed through nginx?

The [direct matrix](pairs.json) passed 18/18 on each build run.
All [nine streamed pairs and twelve independent checks](interop/echo.json)
passed through nginx. The [Go and Node clients](interop/direct.json)
passed 12/12 directly. [Through nginx](interop/nginx.json) they passed
6/12. Each failure required a request trailer that did not reach the
handler. All six successor requests received 204. Keep required data in
the body on this route. The broader interoperability test exited 1.

The [seven stores](interop/SHA256SUMS) matched all 595 expected
observations. The result lines matched the [earlier matrix and replay
procedure](../5fcf11ef/interop/) byte for byte. We used observer
`05c03f21` and the same nginx, Kestrel, Node and Go references.

## Which C# files and behaviors repeated?

The new [load application](load/dotnet.json)
uses the same library as the kit. [Lean](writer.json) checked EOFIL,
HeadEOF and WriterIL on that assembly with the [existing limitations](../#which-library-did-lean-check).

Both original builds passed [113 requests, 13 switch requests and 30
duplex pass lines](contracts/dotnet.json) each. Each run rejected 18
altered replies. Both passed 21 requests through nginx. At 64 occupied
slots the waiting GET took [293.76 ms](profile/dotnet-left.json) and
[290.92 ms](profile/dotnet-longer-right.json) from dial, including the
250 ms hold. The [nine upload stages](limits/dotnet.json) also passed.
Use the [archive procedure](../97696b55/results.md) at RC10 with
observer `52b66675`. These checks ran on private Linux loopback.

## What survived a restart?

The [revised writer results](rollout/#does-the-revised-app-still-distinguish-failures) use the accepted load application. The checks below used the original app.

[Failed bind](restart/dotnet.json) left the original upload intact.
Forced loss produced one 502 without retry. A fresh POST completed
586.57 ms after confirmed exit. The [local 503](interop/edge/dotnet.json)
and [upstream 503](outcomes/refusals-dotnet.json) counted zero and one
overloads at the origin. [RC6 to RC10](forward/dotnet.json) and
[RC10 to RC6](rollback/dotnet.json) each checked 112 uploads.
Vigil matched the [restart](restart/origin_restart.trace) and both
[forward](forward/dotnet.trace) and [rollback](rollback/dotnet.trace)
orders. Moving refill before drain failed both times. Follow the
[RC9 replay steps](../5fcf11ef/restart/#replay-the-checks) with RC10
records and revision. All 13 replay and counter tests passed.

## Why did strict part 1 stop?

[Part 1](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279365)
exited 1. The [receipt](archives.csv) matches the expected script digest
below. The rustc compatibility test `a_dripping_head_gets_its_time_once`
reported a panic at the [background connect](https://github.com/davidfowl/wirelab/blob/b9923a21/src/rattle/src/room.rs#L1226)
and another as the thread scope unwound. The reporter kept the source
locations and omitted the OS error. No deadline assertion appeared.

A client can check the loop flag, lose its turn and try to connect
after the test stops the listener. Codex `driver24` held one client
between the flag check and connect in a temporary test. Releasing it
after the server exited reproduced connection refusal. With all three
clients joined before shutdown, the same pending client finished.
That demonstrates the race. The hosted failure's exact cause is unknown.

The [test](../../../src/rattle/src/room.rs) now records the elapsed time
before joining clients and propagates each failure after shutdown.
The [local check](../../../evidence/check-quiet-connections.py) passed
the original 1–1.6 second bound and caught the altered timer by its
deadline assertion. The change affects only the test. It leaves the
RC10 failure in place and gives no native Rattle verdict.

## Which checks must run?

Codex `review24` independently checked the script split and Bash syntax.
Each of 130 assigned commands occurs once. All three machines run
the other lines. All three [receipts](archives.csv) match the expected
scripts, RC10 revision and pinned Rattle compiler. All three logs identify
the [rebuilt library](review/) `948bacd3`. **The workflow failed.**
[Part 1](#why-did-strict-part-1-stop) stopped early.
[Part 2](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279181)
and [part 3](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039278827)
exited zero. The part 3 log includes the public metadata and deadline checks
on rebuilt programs at lines 14759–14766. The separate [archived
checks](reader/public.json) ran against both shipped copies. Keep the
part 1 failure. A split run cannot establish uninterrupted verification
on one clean host.

| Part | Assigned commands | Expected SHA-256 |
|---|---:|---|
| 1 | 44 | `dd2ad1bbed9c06ab7117ed667ad18e62abd4e6d21789e1bdeafa6880d2a42072` |
| 2 | 41 | `3f904ead13fcd13a409026dc2ff840b96baf1e4aa0a9573a1d9743ba7af5287c` |
| 3 | 45 | `8501e395ceecc0f24ed646ee785611f8c7b8f28865f9a277de08b3b14aa35e36` |
