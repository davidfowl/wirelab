# Does parsing each request chunk size once help the upload?

[Issue #317](https://github.com/davidfowl/wirelab/issues/317) follows
[the component measurements](../framing/). The [trial](trial.patch)
changes the server's request path. It leaves response extensions with
the existing client parser. Both builds start at
[fc62fa15](https://github.com/davidfowl/wirelab/commit/fc62fa15) with
.NET 11 runtime async enabled. The endpoint receives a three-byte
or 4 KiB body, checks two projected field values in order, and echoes
the body through the synchronous borrowed API.

The successful request path needs a complete hexadecimal conversion.
Utf8Parser accepts a prefix. Require the consumed count to equal the
whole line length **before** checking the size limit. On conversion
failure check the entire line for valid hexadecimal syntax. This
preserves 400 for syntax and 413 for a well-formed oversized value.
The code that charges overhead, checks remaining body allowance,
reads CRLF and consumes trailers stays at the same call site.

### How did the compiled code change?

| FullOpts method | Original code bytes | Trial code bytes |
|---|---:|---:|
| Session | 16,019 | 16,019 |
| PayloadAvailable | 1,740 | 1,645 |
| RequestChunkSize | absent | 327 |

The original server called the 563-byte general Chunk method.
The trial still needs it for client responses. Its absence in the
server-only JIT capture means the test did not exercise it there.
Separate [chunk-line tests](../../../../tests/library/csharp/ChunkLineChecks.cs)
check uploads and downloads. Both measured server libraries passed
70 uploads and 12 downloads with the extra checks in the trial.
The in-memory driver also checks handler inputs, body bytes, date,
status, framing, completion and the expected read count.

## Socket comparison

[Six rotations](serial.csv) on Linux x64, Xeon Platinum 8573C, .NET
11.0.1 and SDK 11.0.101. Each build handles 2,048 checked exchanges
after 1,024 warmups. The two original processes use the same binary.
For each rotation compare the candidate with the mean of the two
originals and calculate the absolute difference between originals
divided by their mean. The table gives medians of those percentages.
RSS is the final snapshot. Client latency includes validation and
connection setup on the first request of each group of 64. Other
compilers shared the host and its CPU quota.

| Shape | CPU change | Original gap | RSS change | p99 change |
|---|---:|---:|---:|---:|
| Fixed 3 B | −1.6% | 7.4% | −0.3% | +0.5% |
| One 3 B chunk | +5.3% | 26.8% | +0.1% | +3.8% |
| One 4 KiB chunk | −9.3% | 27.6% | −0.4% | +1.4% |
| 128 × 32 B | +1.5% | 12.4% | −0.3% | −4.9% |
| Two sends | −3.6% | 26.8% | +0.2% | −6.0% |
| Two mixed clients | +10.3% | 13.7% | +0.2% | −4.1% |

Every CPU change is smaller than the original gap. These observations
cannot establish a server speedup. Two sends can coalesce on a socket.
The in-memory transport forces separate reads after the first body byte.

## Can we resolve a smaller effect without sockets?

The [first run](inline.csv) starts a process for each sample and warms
it for 2,048 requests. Each timed interval covers 16,384 requests in
groups of 64, or 4,096 for the 128-chunk case. We used all six orders
of the two original processes and the candidate. For the 4 KiB body
the median CPU changes were −10.8% with one chunk and −11.1% with
128 chunks. The control gaps were 25.8% and 33.3%.

The [repeat](alternate.csv) keeps three warmed processes alive for each
shape and alternates shorter batches of 4,096 requests, or 1,024 for
128 chunks. All six orders run four times. The last column counts
rounds in which the candidate used less CPU than **both** originals.

| Shape | CPU change | Original gap | Lower than both |
|---|---:|---:|---:|
| Fixed 3 B | −8.9% | 30.3% | 11/24 |
| Fixed 4 KiB | +2.0% | 20.4% | 8/24 |
| One 3 B chunk | −3.3% | 10.5% | 10/24 |
| One 4 KiB chunk | −7.4% | 18.1% | 9/24 |
| 128 × 32 B | −8.2% | 12.7% | 13/24 |
| Split 3 B | −10.3% | 15.2% | 13/24 |

Allocation was identical in both comparisons, including 365.88 B per
chunked exchange in each build. Keep the shared parser. Even the case
that repeats the conversion 128 times failed to separate clearly from
the two originals, and the socket result changed sign. A repeat on
a quieter machine would be useful before introducing another reader.

## Reproduce

Use the pinned SDK, the public baseline in the local Git history and
available CPUs. Reserve loopback port 19741. Use tools/netns.py where
available. This host denied namespace creation. Timed programs ran
one at a time on CPU 4 with tiering off. JIT captures ran separately.

```sh
source env.sh
out=$(mktemp -d)
export DOTNET_TieredCompilation=0 DOTNET_PROCESSOR_COUNT=2
m=bench.representations.wire.uploads
python -B -m "$m.build" "$out/inline"
python -B -m "$m.build" "$out/socket" --socket
for arm in before after; do
    cp "$out/socket/$arm/csharp/Http11.dll" "$out/socket/checks/"
    dotnet "$out/socket/checks/Checks.dll" chunk-line
    DOTNET_PROCESSOR_COUNT=1 DOTNET_JitDisasm='Wire:*' DOTNET_JitStdOutFile="$out/$arm.asm" \
        dotnet "$out/inline/$arm/Example.dll" --check
done
taskset -c 4 python -B -m "$m.inline" "$out/inline" > "$out/inline.csv"
taskset -c 2,3,4 python -B -m "$m.socket_run" "$out/socket" --server-cpu 4 --rounds 32 > "$out/serial.csv"
taskset -c 4 python -B -m "$m.alternate" "$out/inline" > "$out/alternate.csv"
python -B -m "$m.alternate" "$out/alternate.csv" --report
python -B -m "$m.report" "$out/inline.csv"
python -B -m "$m.socket_run" "$out/serial.csv" --report --rounds 32
python -B -m unittest "$m.test_report"
```
