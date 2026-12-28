# Is a smaller first read worth it at close?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8146154786) · [Experimental patch](small.patch) · [Paced trials](trials.jsonl) · [Late input](late.jsonl) · [Repeat](confirm.jsonl)

**Keep the existing 8 KiB buffer.** With a 256-byte first read, median
paired CPU during close fell 10.94%. The candidate missed the memory
and final timed CPU gates. A client shutdown also failed once in the
[initial late-input run](incomplete.jsonl). Its cause remains unknown.

## What did we change?

After sending FIN, the listener reads until EOF or cancellation. Under
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) a
peer can still be sending. The candidate rents 256 bytes first. A zero
result on this positive-capacity read ends the drain. After any positive
result it returns the first array and rents the usual 8 KiB for the rest
of the drain. Both paths request clearing on return. The deadline, abort
link and send shutdown are unchanged.

| First read | Original capacity returned | Candidate capacity returned |
| --- | ---: | ---: |
| EOF | 8,192 B | 256 B |
| Positive, then eventually EOF | 8,192 B | 8,448 B |

These are requested capacities. The pool can supply a larger bucket.
The reduction of 7.57 MiB per 1,000 immediate EOFs is a reduction in
nominal clearing work. It does not predict GC allocation or residency.

## How did the task board behave?

All six orders of original, candidate and identical original ran once.
The [phase boundaries](../nginx/phases/#when-do-the-clocks-start-and-stop)
are unchanged. Each launch served three successive groups of 1,000
connections, each with a first GET, 16 waves at 50 ms and a final GET.
All 972,000 responses passed content checks. No throttling was recorded.

Medians across six launches per row. Close CPU covers all three groups.
Open PSS, timed CPU and scheduled p99 refer to the last group. Empty
PSS follows the last drain and a quiet period of at least 250 ms.

| Build | Close µs/socket | Open MiB | Empty MiB | Whole µs/GET | Timed µs/GET | p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 26.13 | 25.69 | 26.26 | 19.80 | 14.81 | 25.01 |
| Small first | 24.05 | 26.70 | 27.46 | 18.34 | 14.47 | 27.14 |
| Original again | 27.43 | 25.67 | 27.02 | 19.90 | 14.74 | 29.11 |

The [gates](../../budget26/factors/#what-passed-the-first-comparison)
compare the candidate to the mean of both originals **within each round**
before taking a median. This can reverse the ordering of column medians.
Whole CPU fell 9.24% but final timed server CPU rose 1.25%. Open PSS
rose 1.99%. Neither open nor empty PSS beat both controls in every round.

The candidate used less close CPU than both controls in four rounds.
The controls themselves differed by up to 31.23% of their mean during
close and 121.46% on scheduled p99. The close interval includes work
until the observer confirms drain. A faster close cannot explain the
whole result. Even setup CPU differed before these peers sent a GET.

| Build | Late waves | Late GETs | Of those, before client write |
| --- | ---: | ---: | ---: |
| Original | 14 | 12,968 | 10,133 |
| Small first | 5 | 4,930 | 3,746 |
| Original again | 9 | 8,569 | 5,659 |

## What if the client keeps writing?

[The second driver](late.py) uses eight threads on CPU 4. Each sends
one GET with connection close, verifies the 1 KiB response and FIN,
then writes the requested number of bytes and shuts down sends. Each
launch handles 200 connections per size in matched rotating orders.
CPU covers the server from before dial through the drain check. Driver
wall time ends when the client jobs finish. Neither isolates the drain.

The first attempt stopped during the candidate's first launch. One
client reported ENOTCONN on shutdown after sending. The driver had
already checked its response and FIN. The failing size was not recorded.
The [partial file](incomplete.jsonl) retains the finished launch and
a summary of the exception. The revised driver records failures by
stage and size and suppresses comparisons at any affected size.

Both complete runs checked 14,400 connections each with zero client
errors and no throttling. Here are paired median changes against the
two controls. A positive change costs more.

| Late bytes | Server CPU | Repeat CPU | Driver wall | Repeat wall |
| ---: | ---: | ---: | ---: | ---: |
| 0 | +4.56% | −7.82% | +3.91% | −9.94% |
| 256 | +2.19% | +13.31% | +4.01% | +11.22% |
| 8,193 | +17.41% | +5.06% | +11.66% | −0.64% |
| 65,536 | −15.05% | −2.38% | −10.89% | −0.96% |

At 8,193 bytes the identical controls differed by up to 50.04% and
29.51% on CPU in the two runs. The results do not establish a reliable
improvement. A successful send cannot establish how many bytes were read.

## Which claims reach the implementation?

[The listener check](check.py) builds temporary .NET 11 listeners from
the same source, instrumenting actual rents, reads and returns. On both
the Linux watched stream and NetworkStream it reuses a socket once then
checks 0, 255, 256, 257, 8,193 and 16,385 late bytes. Two additional
cases abort a pending read after 0 or 257 bytes. The instrumented builds
extend the drain timeout past the test deadline to isolate cancellation.
The Native AOT timings retain the default 100 ms.

* [Lean](Window.lean) proves that either strategy admits a complete
  trace for every finite length and that any accepted trace consumes
  exactly that length. Its input assumes ordered reads, a positive
  capacity and an explicit EOF. It checked the 24 successful sequences
  and nominal clear sizes. It makes no cancellation or elapsed-time claim.
* [Vigil](../../../../../spec/vigil/drain_window.vigil) models one reader
  with one or two leases ending at EOF or cancellation. Its four
  deliberate mistakes overlap leases, return early, leak a lease or
  credit a different reader.
  All [32 recorded orders](../../../../../spec/vigil/traces/drain_window.trace)
  matched. Ticks encode order only. Intermediate positive reads on the
  final lease stay in the byte checks. The model does not explore
  scheduling inside a socket operation or the pool.
* [Paced replay](report.py) checked 864 wave decisions, 54 counts of
  first and continuing misses, 18 process budgets and six paired CPU and
  memory decisions with Lean. Vigil judged 810 adjacent wave pairs.
  Reproducing a missed deadline counts as a correct replay.

## What did the first model miss?

Agent `drain_repro` reproduced the listener and archive checks in a
separate checkout at [47dd820e](https://github.com/davidfowl/wirelab/commit/47dd820e594de94e17284ecebb2c52ef83998fe6)
with the same Vigil executable. The reviewer then changed one argument.

```text
rent(1) → eof(1) → freed(2)
```

Vigil said every property held. The counts balanced and the ordering
was correct. This scenario has one reader, so the new rule checks the
identifier on every mark. The [negative control](../../../../../spec/vigil/check.py)
now fails the `reader` property. The trace encoder assigns reader 1
for a single connection. The fixture checks array identity separately
in C#. Neither establishes correctness across multiple concurrent
readers. The independent rerun covered the initial model and listener
checks. It did not repeat the timing runs.

## Reproduce

Use the [board toolchain](../#reproduce) on Linux x64. The pinned
source is `94f36137`. The application DLL is identical in both builds.
Use two server CPUs, one driver CPU and four CPUs of shared quota. The
captures use the loopback port lock. Run measurements without other load.

```bash
set -e
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/board
m=bench.deployment.footprint.board.drain
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/drain_window.vigil
python -B -m "$m.check"
python -B -m "$m.report"
python -B -m "$m.late"
python -B -m "$m.late" --confirm
python -B -m unittest "$m.test_report"

out=$(mktemp -d)
bash "$d/build.sh" "$out" stock ordinary
bash "$d/drain/build.sh" "$out"
bash "$d/nginx/phases/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
mkdir "$out/repeat"
ln -s "$out"/{stock-ordinary,small-ordinary,client} "$out/repeat/"
for run in "$out" "$out/repeat"; do
    taskset -c 0,1 python -B -m "$m.late" --capture "$run"
    python -B -m "$m.late" "$run"
done
```
