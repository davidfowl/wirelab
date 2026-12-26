# Which field work should move into the C# request loop?

[Issue #318](https://github.com/davidfowl/wirelab/issues/318) takes
[two component observations](../) to the actual .NET 11 runtime async
caller. All builds start at [6d0ee54b](https://github.com/davidfowl/wirelab/commit/6d0ee54b).
The [builder](build.py) changes one decision per disposable copy.

* **Buffered** asks TryBufferedLine for a complete field directly in
  Session. A miss passes its stop index to ReadMore through RequestLine.
  The first request line still goes through Fill. Both paths use the
  existing octet table, CRLF and section limits, and EOF handling.
* **Literal** checks conventional Content-Length spelling inside the
  14-byte length arm before the original ASCII comparison. Host is left
  alone. This scopes the extra check more narrowly than in [#314](../fields/).
* **Folded** uses two safe overlapping little-endian loads spanning
  bytes 0–7 and 6–13. Set the ASCII case bit only in the letter positions,
  leaving byte 7, the hyphen, unchanged in both comparisons. The length
  switch guards the loads. The original validation order and field
  projection stay in place.

[The untimed check](Probe.cs) binds a typed delegate to the compiled
classifier in each build. For Content-Length it checks all 8,192 upper
and lower case combinations and all 256 byte substitutions at each of
14 positions against Ascii.EqualsIgnoreCase. Each build passed those
checks and two batches of each request shape. All projects disable
unsafe blocks or leave them off by default.

## What happened to the generated code?

[FullOpts sizes](codegen.csv) come from running the checks separately.
The buffered change grew Session from 16,019 to 16,598 bytes and
RequestLine from 844 to 1,153. TryBufferedLine appeared as a separate
244-byte method in that build. Inlining in the small #314 harness does
not establish inlining here. Field remained 923 bytes. ProtocolName
grew from 433 to 468 bytes with the literal. Folding gave a 423-byte
classifier and a separate 99-byte IsLength. The sizes are static
method sizes. They do not measure executed instructions.

## Measurements

The first two comparisons use five rotated orders, with fresh processes for the
three candidates and two launches of the same original. Each build
occupies each position once per shape. The reference in each rotation
is the mean of those two originals. The gap is their absolute difference
as a fraction of that mean. Percent changes and gaps below are medians
of the ratios across rotations. Lower is better.

[Socket runs](serial.csv) have 1,024 warmups and 1,024 measured
exchanges per process. The two-client mix includes fixed echoes with
three spellings, a chunked echo with a trailer, small and wide GETs,
32 ignored fields and a long field name split over two sends. TCP can
coalesce sends. RSS is the final snapshot. Client p99 includes reply
validation. The first sample of each 64 usually includes connection
setup, except for the split case.

| CPU change | Buffered | Literal | Folded | Original gap |
|---|---:|---:|---:|---:|
| Fixed 3 B | +4.5% | −1.9% | −25.5% | 33.0% |
| Lowercase length | −27.0% | −0.6% | −6.8% | 22.8% |
| 32 ignored fields | −18.6% | −7.2% | −11.7% | 20.7% |
| Wide GET | +2.7% | +2.1% | −22.7% | 25.8% |
| Chunked echo | −4.3% | +0.4% | −12.3% | 33.3% |
| Mixed | +2.5% | −20.8% | +1.9% | 38.0% |

The literal won only two mixed rounds against both controls. Mixed
p99 changed by +18.6%, −20.0% and −3.3% respectively, against a 16.0%
control gap. Mixed RSS changed by +0.8%, −0.2% and +0.1% against a
0.3% gap. The wide GET and chunked controls never supply a length
field. Their movement argues against interpreting any one number
as a general speedup.

### What changes without sockets?

The [fresh-process comparison](inline.csv) checks 16,384 synchronous
exchanges after 2,048 warmups. The mixed case rotates three length
spellings on the same echo. The wide case is a POST with a 4 KiB
field. The split case forces a read boundary between CR and LF.
Mixed CPU changed by −6.1%, −5.9% and +7.6% against an 11.4% gap.
Buffered reading on 32 ignored fields cost 7.0% more against an
8.2% gap.

The [repeat](alternate.csv) keeps five processes warm on one CPU.
Each shape runs 30 rounds with 4,096 requests per batch. Each build
takes every position, switching direction every five rounds.

| CPU change | Buffered | Literal | Folded | Original gap |
|---|---:|---:|---:|---:|
| Fixed 3 B | −1.1% | −0.4% | −2.3% | 25.4% |
| Lowercase length | −8.9% | −3.4% | −1.9% | 13.5% |
| Mixed spellings | −6.3% | −4.6% | +0.8% | 18.5% |
| 32 ignored fields | −13.7% | −3.8% | −4.8% | 12.4% |
| Wide POST | −1.7% | −1.5% | −0.7% | 8.4% |
| Split CRLF | −8.5% | +4.1% | −2.4% | 14.7% |
| Chunked echo | −4.9% | +3.1% | −2.3% | 19.5% |

The buffered caller beat both original processes in 18 of 30 rounds
on 32 ignored fields and 11 of 30 with mixed spellings. That first
case deserves a quieter repeat. Its CPU effect reversed between
the two in-memory runs. None of the candidates reduced allocation.

## Which of the five component changes should ship?

| Component | Decision and evidence |
|---|---|
| Request target | Keep [the merged exact slash](https://github.com/davidfowl/wirelab/commit/a3315d26). Reusing the validated constant removes 24 B on that path. |
| Request chunk size | Keep the shared parser. [The upload trial](../uploads/) could not separate the change from variation between originals. |
| Status 200 prefix | Keep the writer. [The socket comparison](../../../dotnet/status_prefix/) showed higher median CPU on small replies and no allocation saving. |
| Buffered field reader | Keep RequestLine. The larger caller and mixed latency cost outweigh a possible gain on many ignored fields. |
| Content-Length | Keep the existing ASCII comparison. Both alternatives added code and neither had a consistent mixed-case benefit. |

## Reproduce

Use the pinned tools with 6d0ee54b in local Git history. Linux x64 Xeon Platinum 8573C, SDK 11.0.101, .NET 11.0.1.
Other compiler activity shared the host and CPU quota. Choose available
cores and run one benchmark at a time. Reserve loopback port 19742.
The namespace launcher was unavailable on this host.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 DOTNET_TieredCompilation=0
out=$(mktemp -d)
m=bench.representations.wire.headers
python -B -m "$m.build" "$out/inline"
python -B -m "$m.build" "$out/socket" --socket
python -B -m "$m.codegen" "$out/inline" > "$out/codegen.csv"
taskset -c 4 python -B -m "$m.inline" "$out/inline" > "$out/inline.csv"
python -B -m "$m.inline" "$out/inline.csv" --report
taskset -c 4 python -B -m "$m.alternate" "$out/inline" > "$out/alternate.csv"
python -B -m "$m.alternate" "$out/alternate.csv" --report
taskset -c 2,3,4 python -B -m "$m.socket_run" "$out/socket" --server-cpu 4 --rounds 16 > "$out/serial.csv"
python -B -m "$m.socket_run" "$out/serial.csv" --report
python -B -m unittest "$m.test_report"
```
