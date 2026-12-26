# Does processing several digits together beat Count?

[Issue #312](https://github.com/davidfowl/wirelab/issues/312) compares the
shipping C# reader on [95e1c67](https://github.com/davidfowl/wirelab/commit/95e1c67)
with three disposable alternatives. Keep the existing parser. Packed math
wins consistently at seven and eight digits, but loses on one and two.
The mixed input gives each spelling nearly equal weight, including two
one-digit values and a padded spelling of 3. The test varies digit counts.
Production frequencies may differ.

## What was timed?

The [driver](run.py) extracts the actual Count and long helper, and uses
the [previous direct-call loops and checks](../decimal/Trial.cs). All
six readers passed the 27 existing cases and [71,096 additional checks](Check.cs.inc)
in both builds. Those checks cover all byte values in every position of
each width, selected non-ASCII characters on the text paths, the 16 MiB
limit, and deterministic random digits. All timed component loops allocated zero
bytes. All builds disable unsafe blocks.

* Shipping reads a byte span unless the application needs the original
  spelling. In that case it reads the captured text. One through eight
  digits fit in a signed 32-bit integer. Nine **significant** digits
  exceed the local limit. Keep the existing long path to skip leading
  zeroes and check every remaining digit before deciding 400 or 413.
* [Pairs](Pairs.cs.inc) splits off the last four digits when possible.
  It checks and combines pairs of bytes or full UTF-16 code units.
* [Packed](Packed.cs.inc) only changes byte input. For four to eight
  digits, bounded little-endian loads put the digits into separate
  byte lanes. XOR maps ASCII 0–9 to 0–9. Reject any lane with a high
  bit before or after adding 118. If any high bit was originally set,
  rejection is unconditional. Otherwise no addition can carry across
  lanes. Combine accepted digits into pairs, then groups of four.
  Shorter inputs use a scalar path. The long helper still calls the
  original generic Count on any short significant suffix.
* Framework follows the idea of [Kestrel's byte path](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L94-L116)
  for short fields. Check the first digit, call Utf8Parser for a long,
  and require full consumption. This times the idiom inside our wrapper.
  Kestrel's [tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpRequestHeadersTests.cs#L697-L738)
  informed the byte checks. We did not run Kestrel or Go.

## CPU and generated code

Median process ns per call for byte input including the direct-call
driver. Each cell shows first run / independent rebuild. Six rotations
in each direction per run. CPU 4, .NET 11.0.1, SDK 11.0.101, FullOpts,
one logical .NET processor, Linux x64 Xeon Platinum 8573C. Other compiler
work shared the machine. Raw rounds in [forward](forward.csv),
[reverse](reverse.csv) and [repeat](repeat/).

| Value | Shipping | Pairs | Packed | Framework |
|---|---:|---:|---:|---:|
| 3 | 10.84 / 10.93 | 17.57 / 18.70 | 13.36 / 11.86 | 20.47 / 19.98 |
| 4096 | 16.96 / 17.53 | 29.80 / 32.22 | 17.01 / 20.08 | 29.09 / 33.09 |
| 7654321 | 26.61 / 25.85 | 43.08 / 48.12 | 19.83 / 20.68 | 42.14 / 45.37 |
| 16777216 | 24.94 / 28.78 | 46.99 / 50.89 | 21.19 / 20.39 | 49.02 / 49.79 |
| Shuffled | 48.97 / 48.63 | 70.91 / 74.29 | 44.95 / 45.99 | 56.00 / 60.13 |

The shuffled array uses 16,384 references cycling ten values, including
0, 3, 0003 and one example of each width from two to eight. Packed beat
shipping in 9 then 10 of 12 pairs. Median paired CPU improved 7.8% then
6.8%. For 3, packed cost 24.9% and 27.9% more by the same paired measure.
The 1,024-zero case uses 8,192 calls. Others use 1,048,576.

The shipping byte loop uses a digit range check and two LEAs per digit.
The grouped path has shifts, masks and multiplies and no digit loop on
four to eight bytes. [The actual server](codegen.csv) compiled an 89-byte
wrapper and a 404-byte Packed helper and still needed the original
159-byte Count for long zero-padded spellings. With generated state machines, Session.MoveNext remained
10,661 bytes and Field 923 bytes. [Component sizes](sizes.csv) also
show that the JIT inlined some wrappers into the driver. Adding the
sizes of all compiled methods does not give the hot instruction count.

After [#283](https://github.com/davidfowl/wirelab/issues/283) the
[second capture](runtime/codegen.csv) at c123372 shows the same sizes for
Field, Count, LongOrEmptyLength and Packed. Runtime async generated a
16,073-byte Session in both builds. The earlier 10,661-byte MoveNext
and this Session cover different entry and resumption machinery. Their
size ratio does not predict the cost of a request. We captured the
optimized code twice per configuration and checked the size tables
were identical within each configuration.

[nginx's request handler](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2037-L2046)
calls [ngx_atoof](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_string.c#L1078-L1105).
At the pinned revision GCC 14.2.0 with the kit's default -O produced
a 114-byte scalar function with two arithmetic LEAs and a cutoff check
inside the loop. It accepts an off_t range. [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L1153-L1192)
uses trimmed header strings and ParseUint with 63 bits. Go allows matching
repeated fields. WireLab rejects all repeats. The [nginx check](nginx.py)
ran 80 ordinary responses including padded decimal lengths, chunked
echoes, connection reuse and EOF through the kit's adapter. It passed
on nginx 1.31.12. No cross-server speed comparison follows from this.

## Does the packed reader improve the server?

No reliable server win. The fixed and medium cases split their six pairs.
The GET control never parses a request length, yet showed a larger change
than any length case. The padded case uses the same long helper in both
builds. Other compiler work shared the machine and CPU quota. Differences
of a few nanoseconds in one field are too small to resolve here.

[Six alternating pairs](serial.csv) per case, each with 4,096 checked
exchanges after 1,024 warmups. Each fixed-length case echoed the same
three bytes with the same response signature. The table gives median
within-pair percentage changes, packed relative to shipping. Negative
means lower. CPU wins count pairs with lower server process CPU per
exchange. RSS is the server's resident memory after each run. The p99
column compares client latency including reply checks. The first exchange
of each group of 64 includes connection setup.

| Request | CPU | CPU wins | RSS | p99 |
|---|---:|---:|---:|---:|
| Length 3 | −3.0% | 3/6 | +0.1% | +16.4% |
| Seven zeroes then 3 | −2.6% | 3/6 | −0.2% | +22.0% |
| 1,024 zeroes then 3 | −11.7% | 5/6 | −0.5% | −1.2% |
| GET / | −17.6% | 6/6 | +0.1% | −24.2% |
| Chunked echo | −9.8% | 4/6 | +0.1% | −20.1% |

The separate [allocation pass](alloc.csv) on 95e1c67 measured
478.00 → 478.75 B per exchange for 3, 479.05 → 478.76 B for the
eight-digit spelling and 478.40 → 477.74 B for the long spelling.
Two samples per build and case use reversed order. Each covers
4,096 dispatch intervals after 1,024 warmups, including listener
and runtime activity. The conversion itself allocates nothing in the
isolated loops.

### What about runtime async?

The [runtime async comparison](runtime/serial.csv) at c123372 repeated
all 60 measurements on the same host with the same settings, followed
by a [separate meter pass](runtime/alloc.csv). CPU, RSS and p99 use
median within-pair changes. Allocation uses the median bytes per
exchange in each build over two runs.

| Request | CPU | CPU wins | RSS | p99 | Allocated B before → after |
|---|---:|---:|---:|---:|---:|
| Length 3 | +5.7% | 3/6 | −0.2% | +1.8% | 599.55 → 599.36 |
| Seven zeroes then 3 | +34.9% | 2/6 | −0.1% | −5.7% | 532.77 → 579.22 |
| 1,024 zeroes then 3 | −4.7% | 3/6 | 0.0% | −0.1% | 582.96 → 580.36 |
| GET / | −9.0% | 3/6 | −0.1% | −6.6% | 320.24 → 317.03 |
| Chunked echo | +7.1% | 2/6 | −0.2% | +15.8% | 935.77 → 960.96 |

There is no repeatable advantage here. Large changes on controls and
reversals across builds make it difficult to attribute the socket results
to decimal parsing. The application, listener and scheduling also
contribute to the allocation counts. Comparing the two tables does
not isolate the cost of runtime async. That would need an interleaved
experiment on otherwise identical sources.

## Reproduce

Use the pinned tools and this study directory on top of 95e1c67
for the first capture or c123372 for runtime async. The extracted
numeric methods are identical. The C# server build differs. Reserve
loopback ports 19686–19688. Choose available CPUs and run each timing
in isolation. The JIT listings are temporary. The controls and repeats
keep every measured CPU sample in nanoseconds per call.

```sh
source env.sh
out=$(mktemp -d)
m=bench.representations.length.packed
for name in first repeat; do
    taskset -c 4 python -B -m "$m.run" "$out/$name"
done
python -B -m "$m.report" "$out/first" "$out/repeat"
python -B -m unittest "$m.test_report"
export DOTNET_PROCESSOR_COUNT=2
python -B -m "$m.run" "$out/socket" --server Packed
server=bench.representations.length.decimal.server
taskset -c 2,3,4 python -B -m "$server" "$out/socket" serial --server-cpu 4 --rounds 64 > "$out/serial.csv"
taskset -c 3,4 python -B -m "$server" "$out/socket" alloc --server-cpu 4 > "$out/alloc.csv"
python -B -m "$m.socket_report" "$out"
python -B -m "$m.codegen" "$out/socket" > "$out/codegen.csv"
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/nginx"
objdump -d --disassemble=ngx_atoof "$out/nginx/objs/nginx"
python -B -m "$m.nginx" "$out/nginx/objs/nginx"
```
