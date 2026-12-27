# Should the request loop get full optimization on first use?

[CPU #295](https://github.com/davidfowl/wirelab/issues/295) ·
[Previous two-method trial](../early_tier/)

## Decision before measurement

Every C# connection enters [Wire.Session](https://github.com/davidfowl/wirelab/blob/af1ead2198aa13c71e286088e3499e8ffdc15748/src/csharp/Server.cs#L741-L1025).
It starts the first read, parses requests, coordinates the application
and awaits each reply. The [earlier caller study](../../representations/wire/headers/)
measured 16,019 bytes of optimized machine code for Session. The
[tiered JIT thread](../cpu/) was busier early in server life. Neither
measurement tells how much CPU went into compiling this method.

Try AggressiveOptimization on Session alone in a temporary copy. Expect
less early CPU per GET if that saves a costly second compilation. It
could also raise startup CPU or lose later profile feedback. Keep all
method bodies identical, with the existing runtime async, cancellation,
admission, response, slot and socket ownership rules. Retain the
blocking-handler probe. Stop before any timing comparison if the
first Session listing in the stock store already shows FullOpts or
the altered build fails to switch tiers. Native Blood and Rattle do
not use this .NET JIT.

Use the unchanged [short store comparison](../early_tier/run.py) and
[CPU rule](../early_tier/report.py). Run stock, early, early, stock.
Each launch serves four concurrent senders, a 64 KiB stored response
and 4,096 checked GETs after each of two warmups of 1,024 and 8,192.
The slower candidate has to beat the faster stock by at least 10%
and more than the stock spread in each window and for lifetime CPU
including setup and both warmups. Observe client CPU, runnable wait
and latency separately and record server PSS. Keep any failures.

## What is isolated?

The [builder](build.py) makes a single Release store host and two
Http11 libraries from af1ead21, then copies the same host to both.
It reuses [the PE inspector](../early_tier/Inspect.cs.in) with one
allowed method instead of two. This checks metadata order, names,
signatures, method attributes and body bytes, including exception
regions. Matching IL does not check all other metadata, machine code
or runtime scheduling. Comparing the original with itself must fail
the expected-change check with exit 42.

The [control](control.py) asks for JIT listings only on separate
launches of the actual store. Each size starts fresh, stores a value
and checks two GETs on one connection. Keep only Session headings.
A first listing does not say which code ran during later measured
requests. Startup includes the readiness connection and seed PUT.
One Session handles multiple GETs before the connection retires.

In separate launchers using the same libraries, hold a synchronous
handler for two seconds and require eight warmed connections to
answer in that window. Check both default and single-socket-thread
settings. The [existing protocol](../DISPATCH.md) excludes new accepts.
This candidate changes no concurrency rule.

The [capture](capture.py) requires the two size and callback controls
against its exact library and host digests. The [report](report.py)
uses [Separation.lean](../../scale/kestrel/fields/replies/Separation.lean)
on the observed integer CPU totals. Its theorem applies to equal request
counts and assumes truthful process clocks. The two stock starts give
a noise control. This cannot establish significance. Matched tiered JIT
thread time can include unrelated methods and omit compilation on other
threads. Aggregate client runnable wait may exceed elapsed time.
Sampled proportional set size can miss peaks and cannot attribute
allocations. The middle two launches run back to back on a variable host.

[Release output](build.txt) records 906 identical method bodies, the
single flag change and the unchanged control. All three builds had
zero warnings. The inspector rejected stock versus stock with exit 42.

Codex root independently ran both PE checks against those libraries
at 77b308d0 and raised a useful objection. Did we optimize a wrapper
that launches a state machine? In both DLLs the
[pinned inspector](https://github.com/davidfowl/wirelab/blob/af1ead21/verification/inspect/Program.cs#L417-L437)
resolved the async declaration and implementation to Wire.Session,
token 100663386 within each module. It would reject ambiguous async metadata
by construction. [The recorded bodies](layout.jsonl) have 2,793 IL
bytes with the same digest and the runtime async bit. The flag difference
is 512. [The check](layout.py) also requires the two Fill, three
RequestLine and eleven AsyncHelpers call sites. This trusts the
inspector and runtime. Reversing a synthetic symbol list still passes
the counts. The PE comparison separately requires unchanged body bytes.

Codex root also reproduced both inspector outputs independently and
found the entire body objects equal. The [actual store listings](control.jsonl)
started with Instrumented Tier0 in both stock processes and FullOpts
in both early processes. The 3-byte and 64 KiB controls each completed
the two GETs. On each library, all 8 default and all 8 single-socket-thread
probes completed while the separate handler was held. These are
short progress checks. We did not run the full dispatch matrix, the
portable suite, Native AOT or sustained traffic.

## Keep the default tier

Neither set of four launches passed any CPU comparison. All 65,536
measured GETs passed the driver checks across the two sets. The Go
driver checks each 200 status, length, absence of transfer coding
and body. The pattern repeats every 256 bytes and can hide a shift.
The [first series](trials.jsonl) overlapped Blood compilation and
TLC and Lean checks on the same two CPUs. We kept it and ran
[the same launches again](reserved.jsonl) after reserving CPUs 0–1
for this comparison among collaborating agents. This does not isolate
the machine. All other libraries, binaries and workload settings
stayed the same.

Server process CPU in µs per checked GET. Lifetime divides by
17,408 GETs per process, including the warmups. Setup CPU in ms.
PSS is the largest sample across both windows, in KiB.

| Series | Library | Setup | First | Later | Lifetime | Peak PSS |
|---|---|---:|---:|---:|---:|---:|
| Shared | Stock | 403.87 | 145.16 | 273.07 | 202.09 | 45,344 |
| Shared | Early | 355.72 | 292.06 | 282.29 | 310.55 | 51,565 |
| Shared | Early | 454.08 | 180.45 | 171.49 | 242.58 | 54,515 |
| Shared | Stock | 419.25 | 186.75 | 52.63 | 233.18 | 45,193 |
| Reserved | Stock | 239.76 | 173.62 | 94.24 | 129.10 | 44,360 |
| Reserved | Early | 248.39 | 217.28 | 171.27 | 152.98 | 47,980 |
| Reserved | Early | 310.48 | 108.58 | 100.98 | 126.84 | 47,472 |
| Reserved | Stock | 215.23 | 268.43 | 99.40 | 153.70 | 44,014 |

The first window reversed direction within each series. Later CPU and
peak PSS rose in all four pairs. Lifetime CPU rose 53.67% and 4.03%
in the first series, then rose 18.50% and fell 17.48% in the repeat.
Client scheduling varied too. The following repeat measurements give
first and later observations. CPU and matched runnable wait are µs/GET.

| Library | Client CPU | Client wait | Client p99 ms | Server tiered JIT CPU |
|---|---:|---:|---:|---:|
| Stock | 75.97 → 51.88 | 146.93 → 88.39 | 7.22 → 2.83 | 27.56 → 13.12 |
| Early | 86.47 → 67.28 | 209.21 → 156.81 | 13.04 → 4.47 | 38.20 → 29.85 |
| Early | 51.18 → 47.89 | 102.22 → 98.47 | 3.09 → 3.75 | 26.15 → 16.04 |
| Stock | 99.25 → 51.54 | 215.32 → 96.75 | 19.99 → 2.64 | 66.29 → 20.68 |

These short windows cannot attribute a change to code generation or
predict a warm comparison. The [separate matched run](../../scale/#all-servers-at-bd5c8d55)
reported warm 64 KiB medians of 26.0 µs/GET for C#, 24.5 for four
nginx workers and 20.2 for one. Keep #295 open. Before another hint,
measure which methods actually compile again during these GETs.

Codex root independently ran [the replay and 23 tests](https://github.com/davidfowl/wirelab/tree/c640a964/bench/csharp/session_tier)
in a separate archive. Lean agreed on all six failed comparisons.
No independent timing repeat.

## Reproduce

Linux x64, .NET 11 SDK 11.0.101 with runtime async and server GC in
the store. The [pinned driver](../stack_pair/run.py) was built with
Go 1.27.5. Lean 4.19.0. This host denied network namespace creation
with EPERM. We coordinated exclusive loopback with a timing lock and
port 18125 with the existing interop lock. Dispatch probes use
ephemeral ports. Other builds can still share the CPU quota.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.session_tier
python -B -m unittest "$m.test_report" bench.csharp.early_tier.test_report
python -B -m "$m.report"
d=$(mktemp -d)
python -B -m "$m.build" "$d/app"
git archive af1ead2198aa13c71e286088e3499e8ffdc15748 verification/inspect | tar -xC "$d/app/tree"
dotnet build "$d/app/tree/verification/inspect" -c Release --disable-build-servers -o "$d/app/reader"
python -B -m "$m.layout" "$d/app" > "$d/layout.jsonl"
python -B -m bench.scale.copy_path.build "$d/driver"
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$d/app" > "$d/control.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" \
    "$d/app" "$d/driver/client" "$d/control.jsonl" > "$d/trials.jsonl"
python -B -m "$m.report" "$d"
```
