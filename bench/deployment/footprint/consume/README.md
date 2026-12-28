# When can an upload skip the full body array?

[Application](Program.cs) · [Raw measurements](trials.jsonl) · [Replay](report.py) · [Issue 296](https://github.com/davidfowl/wirelab/issues/296)

**Eight simultaneous 16 MiB chunked uploads peaked at 43 MiB RSS with
incremental validation and 323–325 MiB with buffered validation.**
Both handlers checked every byte and required exactly the same length.
The incremental handler can forget each slice after checking it. Use
the buffered API when the handler must keep a contiguous copy.

The [previous experiment](../credit/idle/) measured how little staging
storage was reused after idle. This one asks when we can skip staging.
It leaves the server library, pool configuration and runtime alone.

## What changes in the handler?

1. Both versions register one POST endpoint with eight slots. The
   identifier in the query selects a different expected byte for each
   upload. A GET to a separate health endpoint needs no upload slot.
2. `Endpoint.Buffered` waits for a complete body. The server can hold
   staging blocks and a separate array the application may keep.
   The handler calls `IndexOfAnyExcept` on that array.
3. `Endpoint.Streaming` reads into a single rented 16 KiB window per
   handler. It checks each returned span and the running length, waits
   for the decoded end, then returns the cleared rental before joining
   the completion gate. [ReadRequestAsync](../../../../src/csharp/Server.cs#L513-L535)
   still copies each slice from the connection input.

[Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestStream.cs#L115-L151)
copies available pipe bytes into the destination and advances by the
amount copied. [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L537-L562)
selects a chunk decoder or length-limited reader and
[reads into the caller's slice](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L878-L895).
These are source comparisons. Only WireLab ran here.

## What did each upload cost?

A and B are independent launches of the identical buffered application.
S runs the same binary in streaming mode. Each row shows A / B / S.
For repeated use take the median of waves 2–4 per process, then the
median of three processes per label. Peak RSS uses the largest recorded
Linux VmHWM for each process across all four waves.

| Content per upload | CPU ms/upload | Allocated KiB/upload | Content MiB/s | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: |
| 1 MiB fixed | 4.24 / 5.61 / 2.58 | 1,036 / 1,086 / 12 | 144 / 202 / 330 | 61 / 62 / 41 |
| 1 MiB chunked | 4.77 / 3.13 / 1.71 | 1,089 / 1,062 / 18 | 108 / 149 / 131 | 66 / 64 / 41 |
| 16 MiB fixed | 35.19 / 27.87 / 12.19 | 22,471 / 22,688 / 76 | 636 / 759 / 1,600 | 323 / 263 / 43 |
| 16 MiB chunked | 22.51 / 31.18 / 12.70 | 31,041 / 31,354 / 64 | 734 / 691 / 1,173 | 325 / 323 / 43 |

For both 16 MiB cases S used less CPU and delivered more content per
second than both controls in all three matched batches. For 1 MiB
chunked bodies S beat both controls on throughput in **zero of three**
batches. First-use costs varied even more. The first 16 MiB chunked wave
cost 144.54 / 37.00 / 10.35 ms of CPU per upload. The replay prints
first and repeated results separately.

At one second quiet after repeated 16 MiB chunked waves, process PSS
was 306.64 / 304.56 / 38.69 MiB. Allocated bytes count managed
allocation traffic. Neither RSS nor PSS isolates live objects.
The original replay required nondecreasing VmHWM. Six 1 MiB processes
failed that assumption by up to 276 KiB. The replay shows the decreases
and uses the maximum sampled value. We cannot infer a hard memory ceiling.

## Why a 503 can hide a missing check

Eight 100 Continue responses leave zero buffered credit in A and B.
S still has the entire budget. A ninth POST must receive 503 before it
sends content. The health GET must still return 200. All eight handlers
then finish, send 200, close and restore full credit.

The [control](control.py) changes only the application's upload slot
count in a temporary build. It measures the ninth request's first
response with eight accepted heads still waiting for content.

| Slots | Buffered | Streaming |
| ---: | ---: | ---: |
| 8 | 503 | 503 |
| 9 | 503 | 100 Continue |

The exhausted byte budget alone can explain the buffered 503. On the
streaming path the additional slot becomes visible. This reproduces
the ninth-request prediction of [Vigil's ignored slot mutant](../../../../spec/vigil/consume.vigil).
The model checks sampled balances, ordering and responses. It cannot
observe the private slot counter or events between samples.

[Lean](Validate.lean) proves that both validation predicates agree
for every finite segmentation and that the running count stays within
the declared application limit. This assumes ordered decoded slices,
a verified end, correct byte comparisons and a limit representable in
Int32. It does not prove the decoder or the compiled handlers. Both
live applications also rejected one byte short and a wrong final byte
under each framing without entering the completion gate.

## Reproduce

The [library revision](https://github.com/davidfowl/wirelab/commit/e64950c1ea88b6b1666e5237c97bf6a262a0184f)
ran on Linux x64 with .NET SDK 11.0.101, server GC and a four-CPU
quota. The driver used CPU 4 and the server used CPUs 0 and 1 on
locked loopback. No wave reported quota throttling. Each of the
36 processes warmed only the health route. The label order rotated
ABS, BSA, SAB. Each launch sent four waves of eight uploads in
64 KiB content blocks, for 1,152 uploads across 144 waves.

Server CPU and managed allocations include probes and sampling, divided
by eight. Content rate divides decoded bytes by wall time from the
initial sample through completion and budget recovery. This includes
client scheduling, the two probes and the gate. It excludes the quiet
interval. These are batch costs. Individual upload tail latency and
performance with 1,000 idle connections remain separate questions.

From the repository root with the pinned tools installed, replay the
archive and run the controls before capturing new measurements.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/consume
m=bench.deployment.footprint.consume
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/consume.vigil
lean -DwarningAsError=true "$d/Validate.lean"
python -B -m unittest "$m.test_report"
python -B -m "$m.report"

dotnet build "$d/Credit.csproj" -c Release --disable-build-servers
python -B -m "$m.control"
out=$(mktemp -d)
taskset -c 4 python -B -m "$m.capture" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl"
```
