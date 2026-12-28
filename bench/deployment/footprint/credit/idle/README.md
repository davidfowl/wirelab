# Does a quiet listener give memory back before the next burst?

[Ordinary processes](trials.jsonl) · [Pool event diagnostics](pool.jsonl) · [Replay](report.py)

**Between one and fifteen seconds of quiet, PSS fell by just 4 to
32 KiB in four .NET 11 processes.** No collection was recorded during
those pauses. The full 128 MiB upload budget was available throughout
the sampled checkpoints. These are observations of a short idle period.
They cannot predict the eventual footprint.

## What did the next wave cost?

Each row is one fresh server process at [7335df37](https://github.com/davidfowl/wirelab/commit/7335df37d54970faebf4d58df04e5b345160131e).
Memory is Linux PSS. Allocation is managed bytes from the initial
sample to budget return in wave three. CPU includes the two probes.

| Run | PSS at 1 s | At 15 s | After wave 3 and 1 s quiet | Wave 3 allocated | Wave 3 CPU |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed 1 | 232.56 MiB | 232.56 MiB | 247.22 MiB | 179.43 MiB | 232 ms |
| Chunked 1 | 338.30 MiB | 338.27 MiB | 334.17 MiB | 247.38 MiB | 297 ms |
| Chunked 2 | 312.37 MiB | 312.34 MiB | 294.57 MiB | 246.53 MiB | 282 ms |
| Fixed 2 | 229.87 MiB | 229.84 MiB | 270.62 MiB | 178.61 MiB | 301 ms |

Every wave delivered 128 MiB of content. All 32 waves across both
builds passed the admission, health, payload, response and drain checks.
There were no reported quota throttles in the wave windows. CPU varied
widely, including 1,212 and 410 ms for the first two chunked cold starts.

## How much came from the shared pool?

Four separate observer processes measured the following byte volumes
in wave three. Rented minus freshly allocated gives the reused volume.

| Run | Rented | Fresh | Reused | Dropped |
| --- | ---: | ---: | ---: | ---: |
| Fixed 1 | 63.5 MiB | 51.25 MiB | 12.25 MiB | 51 MiB |
| Chunked 1 | 127.5 MiB | 117.375 MiB | 10.125 MiB | 116.75 MiB |
| Chunked 2 | 127.5 MiB | 114.5 MiB | 13 MiB | 114.375 MiB |
| Fixed 2 | 63.5 MiB | 48.75 MiB | 14.75 MiB | 48.125 MiB |

No large pool drops or trims were observed during the four idle
intervals. Most returned bytes were dropped during the waves themselves.
[BodyBuffer](../../../../../src/csharp/BodyBuffer.cs) can move to the
final array halfway through a fixed request. It stages a chunked body
until completion. The difference in rentals suggests measuring a
bounded alternative to staging before increasing pool capacity. A
larger pool could keep more pages resident.

## What did we observe?

The [parent workload](../) opens eight connections and waits for
eight complete 100 responses. Each handler checks a distinct 16 MiB
body and waits. Before any handler can finish, another POST must get
503 and a health GET must get 200. We verify replies, EOF, restored
credit and socket drain after every wave. Each process runs four waves.

After the second wave the driver observes the empty socket table and
samples the host. That observation starts its monotonic clock. It
samples again at or after one, five and fifteen seconds. Sampling
uses the host's control pipe. No HTTP traffic or forced GC occurs
during the pause. The ordinary interval after waves one and three is
one second. The long pause is always in the same position, so we
cannot isolate its effect from warmup and collection history.

[The Vigil rule](../../../../../spec/vigil/upload_idle.vigil)
checks the observed times and public budget, including the third
wave's grants and return. Only the three due instants are calculated.
Late checkpoints remain late in the recording. This checks a lower
bound on the pause, with no upper bound on restart latency.

[The pool observer](Pool.cs.in) follows the earlier
[upload experiment](../../../../csharp/PoolProbe.cs). It counts
events from the process-wide shared byte pool for capacities of
at least 64 KiB. This includes all users of that pool. The probe
can affect scheduling and allocation, so we keep its results apart
from ordinary process costs. Its HTTP library and runtime settings
match the ordinary host byte for byte.

[Lean](Pool.lean) verifies the volume calculation between balanced
samples. We assume that each new rental contributes its capacity once
to allocations and once to rentals, and that the observer sees every
event in scope. One array rented twice counts twice. Reuse can occur
within a wave. Neither these counts nor PSS establish which pages or
which individual arrays came from the previous wave.

## Reproduce

From the repository root on Linux x64 with the [parent setup](../#reproduce),
run the observers separately from ordinary timing. The host uses CPUs 0
and 1 with .NET 11 server GC. The driver uses CPU 4. The shared
quota is four CPUs. We used the locked loopback fallback.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/credit
m=bench.deployment.footprint.credit
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report" "$m.idle.test_report"
python -B -m "$m.idle.report"

out=$(mktemp -d)
dotnet build "$d/Credit.csproj" -c Release --disable-build-servers
bash "$d/idle/observer.sh" "$out/observer"
taskset -c 4 python -B -m "$m.idle.capture" "$out/pool.jsonl" --observer "$out/observer"
taskset -c 4 python -B -m "$m.idle.capture" "$out/trials.jsonl"
python -B -m "$m.idle.report" "$out/trials.jsonl"
python -B -m "$m.idle.report" "$out/pool.jsonl" --observer "$out/observer"
```
