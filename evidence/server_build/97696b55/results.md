[RC8](README.md) · [Paired builds](https://github.com/davidfowl/wirelab/actions/runs/52919282576) · [Archive digests](archives.csv)

# What passed on the first four RC8 builds?

**Pass the HTTP behavior gate for C# on the private origin. Hold deployment.**
The two C# builds passed all six public profiles, request streaming and
handoff. The [RFC audit](../../RFC9112.md) accounts for 118 server
requirements. The [accepted restrictions](../../../bench/soak/origin/#private-origin-contract)
apply only to this route. Client TLS and proxy work remain in
[#6](https://github.com/davidfowl/wirelab/issues/6). Keep Blood on hold
for incomplete replies and score Rattle against its own artifacts.

The [independent comparison with RC6](impact.md) supports carrying
forward the RFC mapping and proof scope. We tested the new binaries.
The verdict for one gate does not override missing evidence in another.
All results remain provisional for release until [strict verification](https://github.com/davidfowl/wirelab/actions/runs/52917531915)
and independent review are complete.

| Check on 31 December 2026 | C# .NET 11 JIT | Blood |
|---|---:|---:|
| Schedules on each of two copies | [3,908](dotnet.json) | [3,908](blood.json) |
| RFC requests / switch requests / duplex cases per copy | [113 / 13 / 30](contracts/dotnet.json) | [113 / 13 / 30](contracts/blood.json) |
| nginx requests on each copy | 21/21 | 21/21 |
| Waiter from dial, first copy | [279.81 ms](profile/dotnet-left.json) | [254.86 ms](profile/blood-left.json) |
| Waiter from dial, second copy | [307.63 ms](profile/dotnet-longer-right.json) | [253.81 ms](profile/blood-longer-right.json) |
| Occupied slots / completed exchanges after drain per copy | 64 / 66 | 64 / 66 |
| Upload admission under shared limits | [9 stages](limits/dotnet.json) | [9 stages](limits/blood.json) |
| nginx full, then one slot released | [503 then 200](interop/edge/dotnet.json) | [503 then 200](interop/edge/blood.json) |
| RC6 to RC8, uploads checked | [112/112](forward/dotnet.json) | [112/112](forward/blood.json) |
| RC8 to RC6, uploads checked | [112/112](rollback/dotnet.json) | [112/112](rollback/blood.json) |

## Which conclusions depend on earlier runs?

- **HTTP behavior.** The [six profiles and two probes](../coverage.py)
  cover 374 server schedules, 48 request bodies and 3,486 handoffs per
  build. The 15,632 executions repeat the same schedules four times.
  The separate [contract runner](contracts.py) used RC8's exact RFC
  and duplex modules, including the documented Blood exception. Each
  RFC run rejected 18 altered replies. The audit found 108 public rows,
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
  all 32 MiB returned. Both C# runs beat one second including the wait.
  Keep the [1,431 ms observation](../../../bench/soak/origin/slots/)
  on the earlier build. These checks cannot establish tail latency.
- **Mixed versions.** [RC8 C# and Blood with RC6 Rattle](interop/rc6-rattle.json)
  passed 18 direct streaming and trailer sequences and 21 more
  [echo and reuse sequences](../../../comparison/duplex/echo.py).
  The latter include nine streamed pairs through nginx and twelve
  buffered or Continue sequences from an independent observer.
  This is a compatibility result. Only a matrix with three RC8
  archives can establish same-version interoperability.
- **Operations.** Each version change began with 55 pending uploads.
  The old listener stopped accepting work and drained. The new origin
  accepted another full wave of 56 after the handover. Two deliberate
  overflow requests per run got 503. Both directions passed offline
  replay and the applications matched their original digests after
  shutdown. RC6 has no approval as a production fallback. The two
  builds ran on private loopback with counters disabled for the swap.

## Who returned the 503?

**The final status alone cannot tell the operator.** On the first copy of
each [load program](load/) we checked both sides of the proxy with
`--outcomes`, 64 connection slots and 32 MiB of upload credit.

| Origin | When nginx was full | When origin credit ran out | Fresh request after release |
|---|---|---|---|
| [C#](outcomes/refusals-dotnet.json) | 68 completed, 0 overloads | 14 completed, 1 overload | 200 in both runs |
| [Blood](outcomes/refusals-blood.json) | 66 completed, 0 overloads | 14 completed, 1 overload | 200 in both runs |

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
for lang in dotnet blood; do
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
