[RC8](README.md) · [Paired builds](https://github.com/davidfowl/wirelab/actions/runs/52919282576) · [Archive digests](archives.csv)

# What passed on all six RC8 builds?

**C# passes HTTP behavior and interoperability on the private route. Hold deployment.**
The two C# builds passed all six public profiles, request streaming and
handoff. The [RFC audit](../../RFC9112.md) accounts for 118 server
requirements. The [accepted restrictions](../../../bench/soak/origin/#private-origin-contract)
apply only to this route. Client TLS and proxy work remain in
[#6](https://github.com/davidfowl/wirelab/issues/6). Keep Blood on hold
for incomplete replies and Rattle for memory and throughput.

The [independent comparison with RC6](impact.md) supports carrying
forward the RFC mapping and proof scope. We tested the new binaries.
All results remain provisional for release until [strict verification](https://github.com/davidfowl/wirelab/actions/runs/52917531915)
and independent review are complete.

| Check on 31 December 2026 | C# .NET 11 JIT | Blood | Native Rattle |
|---|---:|---:|---:|
| Schedules on each of two copies | [3,908](dotnet.json) | [3,908](blood.json) | [3,908](rattle.json) |
| RFC requests / switch requests / duplex pass lines per copy | [113 / 13 / 30](contracts/dotnet.json) | [113 / 13 / 30](contracts/blood.json) | [113 / 13 / 51](contracts/rattle.json) |
| nginx requests on each copy | 21/21 | 21/21 | 21/21 |
| Waiter from dial, first copy | [279.81 ms](profile/dotnet-left.json) | [254.86 ms](profile/blood-left.json) | [254.43 ms](profile/rattle-left.json) |
| Waiter from dial, second copy | [307.63 ms](profile/dotnet-longer-right.json) | [253.81 ms](profile/blood-longer-right.json) | [254.35 ms](profile/rattle-longer-right.json) |
| Occupied slots / completed exchanges after drain per copy | 64 / 66 | 64 / 66 | 64 / 66 |
| Upload admission under shared limits | [9 stages](limits/dotnet.json) | [9 stages](limits/blood.json) | [9 stages](limits/rattle.json) |
| nginx full, then one slot released | [503 then 200](interop/edge/dotnet.json) | [503 then 200](interop/edge/blood.json) | [503 then 200](interop/edge/rattle.json) |
| RC6 to RC8, uploads checked | [112/112](forward/dotnet.json) | [112/112](forward/blood.json) | [112/112](forward/rattle.json) |
| RC8 to RC6, uploads checked | [112/112](rollback/dotnet.json) | [112/112](rollback/blood.json) | [112/112](rollback/rattle.json) |

## Which conclusions depend on earlier runs?

- **HTTP behavior.** The [six profiles and two probes](../coverage.py)
  cover 374 server schedules, 48 request bodies and 3,486 handoffs per
  build. The 23,448 executions repeat the same schedules six times.
  The separate [contract runner](contracts.py) used RC8's exact RFC
  and duplex modules, including the documented Blood exception. Each
  RFC run rejected 18 altered replies. Duplex lines include summaries.
  Rattle also exercises its hosted adapter. The audit found 108 public rows,
  two fixture or proof rows and eight explicit exceptions. The mapping
  is unchanged from RC6. No claim that all 118 rows ran on these ZIPs.
- **Changed checks.** In a local export of the frozen sources, all 143
  tests in the 19 changed Python test modules passed. The RFC checker
  rejected 19 altered tables. The existing Vigil binary passed all 32
  recorded checks. These include older traces. The first partial export
  omitted data files, so we restored the pinned inputs before scoring.
- **Proxy and admission.** The [profile driver](profile.py) ran ten
  fixed or chunked uploads up to 4 MiB. Each had a tagged successor on
  the same downstream connection, then one 16,385-byte download.
  Each request logged one upstream attempt. A direct credit check
  brought the count to 22. A fresh process then held 64 uploads.
  The GET waited at least 250 ms, completed after one release, and
  all 32 MiB returned. All six runs beat one second including the wait.
  Keep the [1,431 ms observation](../../../bench/soak/origin/slots/)
  on the earlier build. These checks cannot establish tail latency.
- **Mixed versions.** [RC8 C# and Blood with RC6 Rattle](interop/rc6-rattle.json)
  passed 18 direct streaming and trailer sequences and 21 more
  [echo and reuse sequences](../../../comparison/duplex/echo.py).
  The latter include nine streamed pairs through nginx and twelve
  buffered or Continue sequences from an independent observer.
  We repeated the comparison with all three RC8 archives below.
- **Operations.** Each version change began with 55 pending uploads.
  The old listener stopped accepting work and drained. The new origin
  accepted another full wave of 56 after the handover. Two deliberate
  overflow requests per run got 503. Both directions passed offline
  replay and the applications matched their original digests after
  shutdown. RC6 has no approval as a production fallback. The two
  builds ran on private loopback with counters disabled for the swap.

## Can these clients use the private origin?

**Yes, with required data in the body.** All six copies passed the
[actual route](profile/) through nginx. We used the first copy per
language for the following comparisons. The examples and store
exercise the same libraries in other applications. The duplex and echo
checks use the [comparison proxy](../../../comparison/duplex/nginx.conf.in).
Only the separate 21-request checks on each load app use the
[deployment template](../../../bench/soak/origin/paced.conf.in).

Codex reviewer `rc8_acceptance` independently matched all ten ZIP
digests against GitHub and the 18 store inputs against their files.
The reviewer checked the reports offline and agreed with this
interoperability decision. The live runs share the same host.

| RC8 comparison | Result | What the observer checked |
|---|---|---|
| [Native clients, direct](pairs.json) | 18/18 | All nine pairs, streamed echo and duplex trailers |
| [Echo through nginx](interop/echo.json) | 9/9 | Four 262,171-byte echoes per pair and a successor GET |
| Independent reader in the same run | 12/12 | Buffered exchanges and Continue, direct and through nginx |
| [Go and Node, direct](interop/direct.json) | 12/12 | Fixed and chunked uploads, response trailer, 204 on reuse |
| [Go and Node through nginx](interop/nginx.json) | 6/12 | All fixed uploads passed. All six chunked uploads lost the request trailer. |

The proxy comparison exited 1. All six affected clients saw a 200
and the handler reported zero request trailers. The clients checked
the response trailer and a subsequent 204 on the same connection.
The access log cannot establish upstream reuse or identify who sent
100. [RFC 9110 §6.5](https://www.rfc-editor.org/rfc/rfc9110#section-6.5)
permits discarding trailers. These six cases still fail for an app that
needs one. The [private contract](../../../bench/soak/origin/#private-origin-contract)
already excludes that dependency, CONNECT and Upgrade. Keep the
[broader matrix](https://github.com/davidfowl/wirelab/issues/8) open.

**Seven stores matched their stated policies in 595 cases.** Each ran
85 cases including 16 eight-request histories from Lean and four TLC
offer pairs. Kestrel, Go, Node and nginx accepted the tested chunk
extension. The three WireLab origins returned 400, closed and left
the key absent on a fresh GET. Kestrel never sent the tested response
trailers, Go, Node and nginx always sent them and WireLab sent them
when offered. The nginx store cannot expose request trailer delivery.

To repeat, use the [RC6 comparison procedure](../1b9c934e/interop/#repeat-the-comparison)
with [RC8 archives](archives.csv), [these 18 inputs](interop/SHA256SUMS)
and [harness 9a0bbcc6](https://github.com/davidfowl/wirelab/tree/9a0bbcc6ddc78811053e134281dc724c6fb4b582).
The pinned peers were .NET and ASP.NET Core 11.0.1, Go 1.27.5,
Node 24.22.3 and nginx 1.31.12. The store run used CPUs 3 and 4,
the duplex clients CPUs 0 and 1. After dropping the first three
machine-specific path lines, the remaining 139 lines of store output
had SHA-256 `49efae1bdf656174b9446fcf12cb65c4e50ef30ac78c6aaa72b0503da03eddfd`.
The RC8 Rattle kit files matched RC6 byte for byte. Its load app changed.

## Who returned the 503?

**The final status alone cannot tell the operator.** On the first copy of
each [load program](load/) we checked both sides of the proxy with
`--outcomes`, 64 connection slots and 32 MiB of upload credit.

| Origin | When nginx was full | When origin credit ran out | Fresh request after release |
|---|---|---|---|
| [C#](outcomes/refusals-dotnet.json) | 68 completed, 0 overloads | 14 completed, 1 overload | 200 in both runs |
| [Blood](outcomes/refusals-blood.json) | 66 completed, 0 overloads | 14 completed, 1 overload | 200 in both runs |
| [Native Rattle](outcomes/refusals-rattle.json) | 69 completed, 0 overloads | 14 completed, 1 overload | 200 in both runs |

- Two [nginx workers](../../../bench/soak/origin/capacity.conf.in)
  shared 56 uploads. Request 57 got a local 503 with no upstream
  attempt. The origin completed 56 uploads and one replacement GET.
  Direct credit queries account for the remaining completions.
- On a fresh process, eight unfinished chunked uploads each reserved
  4 MiB. A client through [nginx](../../../bench/soak/origin/nginx.conf.in)
  received 100 then 503. The origin counted one overload. After the
  uploads finished, a new POST received 100 then 200. Five direct
  credit queries, eight uploads and that POST account for all 14
  completions. All credit returned.

These are two controlled configurations. The [driver](outcomes/refusals.py)
checks counters at drain and verifies the binaries before and after.
It does not measure live counter visibility or sustained throughput.

The separate [adapter run](outcomes/rc8.trace) passed 68 C#, 76 Blood
and 159 Rattle exchange schedules. [Vigil](../../../spec/vigil/native_listeners.vigil)
accepted all nine listener observations across occupied ports, drains
after handler failure and forced expiry. All three mutants failed as
expected. [Replay](../#how-can-i-check-the-outcome-counters) checks
only those listener marks. The ticks encode observation order only.

## Did the C# build reproduce outside GitHub?

**Both local builds matched the hosted kit and load program.** We used
two new directories on one shared Linux machine, .NET SDK 11.0.101,
a local package cache and the [pinned sources](README.md).
[The build](../build.py) and [comparison](../check.py) checked all
15 distinct kit names per directory. [The load check](../soak.py)
matched all six paths per copy. Both programs passed with and without
counters. Each counted run reported exactly 14 completed exchanges.

In the first run both kits matched. The first copy passed the suite.
On the second, the observer for `shutdown.read.deadline` resumed
242.1 ms late after idle EOF. The suite stopped short of a pass.
We repeated the build once after competing builds finished, with the
process group on three CPUs and `DOTNET_PROCESSOR_COUNT=2`.
Both copies passed all 3,908 schedules, including all 24 shutdown cases.
This leaves the first observation inconclusive. It cannot attribute
the delay to the runtime or prove a shutdown latency bound.

[Three Lean checks](writer.json) passed against the archived
`Http11.dll`. [The runner](../writer.py) matches the extracted IL
for EOF, the head reader and the writer to the checked patterns.
This covers those decisions only. The local builds share a machine
and package cache. Independent clean-machine review remains open.

## Reproduce the archive checks

Use the [recorded ZIPs](archives.csv) with their original names and a
verified [nginx binary](interop/SHA256SUMS). On Linux, source `env.sh`.
Set `zips`, `nginx` and an empty `output` directory to absolute paths.
The local tests used .NET 11.0.1 with two logical CPUs available to
the runtime. They ran outside the sustained-load environment.

```sh
revision=97696b5577fd0298012d3521e4e7ba100a55830c
records=evidence/server_build/97696b55
for lang in dotnet blood rattle; do
  base=(--records "$records" --language "$lang" --revision "$revision")
  python3 -B tools/netns.py python3 -B -m evidence.server_build.97696b55.contracts \
    "${base[@]}" --archive "$zips/candidate-$lang.zip" --output "$output/$lang.json"
  python3 -B tools/netns.py python3 -B -m evidence.server_build.97696b55.outcomes.refusals \
    "${base[@]}" --archive "$zips/load-$lang.zip" --nginx "$nginx" --output "$output/refusals-$lang.json"
  for side in left longer-right; do
    python3 -B tools/netns.py python3 -B -m evidence.server_build.97696b55.profile \
      "${base[@]}" --root "$side" --archive "$zips/load-$lang.zip" \
      --nginx "$nginx" --output "$output/$lang-$side.json"
  done
done
```

For [version changes](../#how-do-we-check-a-change-of-release), use
`--reload --drain` and both load archives. Pass RC6 as the original
for [forward](forward/) and as the replacement for [rollback](rollback/).
Use `--replay` with the same order to validate each saved result.
