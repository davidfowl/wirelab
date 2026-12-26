# Which buffers should survive the next read?

[#304](https://github.com/davidfowl/wirelab/issues/304) follows the
[single-field](../storage/), [borrowing](../borrowing/) and
[classification](../field_cost/) experiments. Start from public 6e6864e
and use the same [endpoint definitions](../specialize/) in each pair.
All three patches apply in temporary copies. No application signature,
production reader or proof changes.

## What the endpoint can promise

A synchronous borrowed callback can copy a field but cannot retain the
span over its container. A reader can discard a complete line once later
decisions have independent storage. A zero chunk ends the need to parse
chunk sizes. Each promise has a different boundary.

* [C#](csharp/) spends 8 B on every connection for a reference. It creates
  a one-element array only on the first qualifying callback. Clearing
  references after use lets the strings die, while the 40 B array remains
  available. A one-request connection costs 8 B more. Two qualifying
  requests save 32 B in total. Across 64 such requests the saving reaches
  39.25 B each. Retainable handlers and repeated fields still need their
  own arrays. The trial leaves both async state sizes unchanged.
* [Blood](blood/) gives initial heads a connection-owned scratch buffer.
  On 64 small GETs it grows once instead of 64 times. It still copies
  2,001 bytes and keeps 64 B through dispatch and idle time. For a wide
  field followed by 63 small requests, dropping the first 8,192 B before
  dispatch cuts total scratch growth from 12,224 to 8,256 B. These are
  capacity changes, not total allocator bytes.
* [Rattle](rattle/) moves the terminal chunk buffer into trailer parsing.
  An 8 B allocation disappears for a tiny trailer. On a common 11-byte
  trailer, resizing the existing vector takes the place of allocating a
  new one. This requests 233 B instead of 228 B during collection with an
  8 KiB reader. Eight fewer bytes remain on the cursor after collection.
  All Rattle numbers here come from **rustc compatibility builds**.
  Native measurements and verdict checks remain outstanding.

The pinned Kestrel [header reset](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L30-L80)
distinguishes presence from reuse. On completion it clears old values
which the new request did not reuse. Its [value tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpRequestHeadersTests.cs#L407-L465)
check identical and changed values. This is a source comparison. We ran
the WireLab checks, including alternating selected values across a
connection. The trial reuses only the container. Carrying an arbitrary
header string across requests would need a separate retention budget.

## Do fewer allocations buy lower server costs?

See the [C#](csharp.csv), [Blood](blood.csv) and [compatibility](rattle.csv)
socket samples and the [longer repeat](repeat/). Each of six rounds
starts an unchanged server twice and the candidate once. Every possible
order occurs once. Within each round use the mean of the two baseline
costs as the reference. Gap is their absolute difference divided by
that mean. Report medians of the percent changes and gaps, and count
how often the candidate beats **both** baselines. A small change inside
the gap provides weak evidence. Medians of the raw levels and paired
percentages can move in different directions.

The table uses the longer run. The single selection uses a 16-byte
value (one) or a 4 KiB value (large). The optional route can omit it
(absent). Blood's wide_first sends one ignored 4 KiB value followed
by 63 small GETs. The rustc chunked cases end with an empty section,
an observed X-Note (echo), or an extra 4 KiB trailer (wide_trailer).
The two socket passes include 4,313,088
timed exchanges in all. The [checks](test_report.py) require matching
signatures across both passes and both copies of the baseline.

| Engine and case | CPU µs before → trial | Paired CPU | Gap | Lower than both | End RSS KiB | p99 µs |
|---|---:|---:|---:|---:|---:|---:|
| C# fresh_one | 215.86 → 234.51 | +9.4% | 4.2% | 1/6 | 48,965 → 49,162 | 702 → 775 |
| C# one | 104.74 → 108.52 | +3.0% | 3.7% | 0/6 | 48,906 → 49,114 | 416 → 422 |
| C# large | 120.64 → 113.44 | -4.9% | 7.9% | 4/6 | 49,196 → 49,492 | 585 → 583 |
| C# absent | 110.59 → 106.36 | -1.4% | 9.4% | 2/6 | 48,815 → 49,000 | 470 → 423 |
| C# mixed | 97.61 → 89.40 | -3.7% | 3.8% | 4/6 | 49,408 → 49,568 | 1124 → 858 |
| Blood fresh_small | 82.98 → 79.11 | -1.9% | 5.4% | 3/6 | 2,292 → 2,308 | 511 → 598 |
| Blood small | 21.87 → 21.25 | -3.3% | 9.3% | 2/6 | 2,292 → 2,308 | 285 → 269 |
| Blood pipeline | 7.08 → 6.82 | +0.4% | 8.1% | 2/6 | 2,317 → 2,332 | 568 → 527 |
| Blood wide_first | 22.56 → 22.20 | +1.0% | 9.4% | 1/6 | 2,388 → 2,392 | 296 → 289 |
| Blood mixed | 31.42 → 31.54 | -1.5% | 3.1% | 2/6 | 2,497 → 2,490 | 436 → 470 |
| rustc empty | 24.07 → 23.37 | -3.3% | 6.8% | 4/6 | 1,751 → 1,670 | 280 → 271 |
| rustc echo | 25.33 → 25.07 | +0.1% | 5.6% | 2/6 | 1,604 → 1,570 | 288 → 302 |
| rustc wide_trailer | 41.23 → 38.79 | -2.4% | 6.2% | 3/6 | 1,718 → 1,710 | 410 → 321 |
| rustc mixed | 34.87 → 33.87 | -2.2% | 3.8% | 3/6 | 1,644 → 1,618 | 498 → 472 |

**Decision.** Keep all three experiments off the production paths.
C# mixed p99 fell 32.4% then 22.8% in paired comparisons. It beat both
baselines in three rounds then four. That is worth a separate test
under load. CPU for one selected field went from −1.3% on the first
pass to +3.0% on the second. The fresh connection paid more CPU on both
passes. Prefer a design that avoids an extra field on every connection
before accepting this tradeoff.

The apparent Blood pipeline gain of 9.9% in the shorter run turned
into a 0.4% increase. Neither exceeded the gap between unchanged
processes. Median end RSS on small GETs was 16 KiB higher on both passes.
Retaining small scratch makes sense only if reducing these
growths has a demonstrated cost advantage.

For rustc the ordinary trailer changed from −2.5% CPU in the short run
to +0.1% in the repeat. A separate measurement of the exact vector
capacities on the pinned native compiler is needed before transferring
the decision. The full server suites and proof chains were not run on
these disposable patches.

Changes in end RSS include code, runtime memory and allocator behavior.
For example, empty trailers on rustc show 1,751 → 1,670 KiB on the
longer run, lower in six rounds. The cursor releases only 8 B earlier.
This experiment cannot attribute the process difference to those bytes.

## Check the compiler output

[Generated code](codegen.csv) uses the same uninstrumented timing
binaries, with JIT output collected separately during the endpoint
checks. Only counts are kept. The C# JIT emitted 10,661 → 10,830
bytes for Session and 9,590 → 9,638 for DispatchAsync. HeaderScratch.Finish
grew from 321 to 400 bytes. Its array allocation helper has two call
sites, one for a lazy first use and one for ordinary arrays. Static sites
are distinct from calls executed. Driving the pipeline check first
produced 357 → 436 bytes for Finish, the same 79-byte increase.

Blood's 4,572-byte read_fields symbol becomes a 454-byte initial_fields
and a 2,019-byte read_fields_into. Total text grows 1,810 bytes.
The rustc read_trailers symbol shrinks from 263 to 247 bytes, while text
grows 116 bytes. GNU size includes more than these symbols. No code-size
change alone establishes a speedup.

## Reproduce

Linux x86-64, Xeon Platinum 8573C, four CPUs of quota, .NET SDK
11.0.101 with server GC and default compiler async, native Blood 0.0.19,
rustc 1.101.0. Other compiler work and checks ran on the host. Each server
runs on CPU 4 and the client on CPU 3. The mixed case uses two client
threads on that client CPU, cycling eight workloads across connections.
Compare builds within one language only.

The [driver](run.py) checks the body, framing, Date, application decision
and final close. The response signature excludes Date. Each timed
process has 1,024 warm-up exchanges and 4,096 measured, then 8,192
measured on the repeat in fresh processes. Fresh cases have one request
per connection, 256 warm-ups and 1,024 then 2,048 measured. Otherwise
connections carry 64 exchanges. The first serial sample includes connect.
Pipeline latency starts at submission of each 16-request batch. Server
CPU includes all threads. RSS and private dirty pages are recorded after
the last reply. Each p99 is measured at the client. A partial C# run was
discarded after two scripts wrote the same file. The clean rerun and
the allocation probe use separate directories and names.

Replay recorded results without rebuilding from the repository root.

```sh
m=bench.representations.lifetime
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
python -B -m "$m.report" --root bench/representations/lifetime/repeat --rounds 128
```

For new data, pick available CPU numbers. Keep the loopback commands
serial and ports exclusive. See each language directory for the
separate allocation or capacity probes and ownership checks.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
m=bench.representations.lifetime
dir=bench/representations/lifetime
out=$(mktemp -d)
mkdir "$out/timing" "$out/repeat"
python -B "$dir/csharp/build.py" . "$out"
python -B -m "$m.blood.build" "$out" before after
python -B "$dir/rattle/build.py" . "$out"
sync "$out"/{before,after}/{blood,rattle,csharp/Example.dll,csharp/Http11.dll}
taskset -c 2 python -B -m "$m.codegen" "$out" > "$out/codegen.csv"
for pass in timing repeat; do
    rounds=64
    if test "$pass" = repeat; then rounds=128; fi
    for engine in rattle blood csharp; do
        taskset -c 3 python -B -m "$m.run" "$out" "$engine" --server-cpu 4 --rounds "$rounds" > "$out/$pass/$engine.csv"
    done
    python -B -m "$m.report" --root "$out/$pass" --rounds "$rounds"
done
```
