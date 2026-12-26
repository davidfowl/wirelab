# When one field or a fixed reply is enough

[Endpoint specialization #262](https://github.com/davidfowl/wirelab/issues/262) ·
[Blood path selection #256](https://github.com/davidfowl/wirelab/issues/256) ·
[C# permit costs #260](https://github.com/davidfowl/wirelab/issues/260) ·
[How admission works](../../../docs/ARCHITECTURE.md#endpoint-plans-and-shared-admission)

The [general endpoints](../endpoints/) already share the result of routing with
the parser, body reader and admission controller. The next useful fact is how
long the callback needs its data. A synchronous echo can finish using the input
before control returns to the server. A fixed greeting needs no request object.

## Choose the smallest contract that covers the application

| Consumer | Bind a field once | Borrow or transfer | Prepare a fixed reply |
|---|---|---|---|
| [C#](Routes.cs) | `Endpoint.Borrowed` with `EndpointField.Required`, `Optional`, `Many` or `None` | Read spans, use `SingleValue` or `SelectedHeaders` and return `request.Echo()` under the write lease | `Endpoint.FixedText` privately holds a UTF-8 reply |
| [Blood](blood/main.blood) | Set `header` and `multiplicity` on the endpoint | Read `req.selected.single()` or the ordered values. Set `res.echo_body` to move the buffer when the callback returns | `prepare_text` supplies immutable text at registration |
| [Rattle](routes.rs) | `required`, `optional` or `repeated` supplies the typed value as the callback's second argument | Read `body()` or consume the view with `into_body()` | `fixed_text` keeps a static string |

The required and optional forms reject a second line, including a duplicate with
the same value. A required field must occur exactly once. Empty counts as present.
These rules count initial field lines and leave value syntax to the application.
The general handler remains useful for retaining an owned request or reading
several names. Declare every input to an application decision. A selected
field does not establish identity, permission or validity of its value.

The request view distinguishes an absent query from a trailing question mark.
Access returns the text after the first question mark without decoding, splitting
or allocating a map. Only the example's exact `?note=yes` enables the trailer
marker on /single and /optional. A trailer cannot supply a missing initial field.
The libraries do not know these route names or this query convention.

C# keeps the borrowed request and echo result stack-only. A single pooled
block can stay rented until output completes. Several blocks still require
materialization for a contiguous span. Blood already borrows input. Moving its
buffer after the callback avoids a second allocation for the echoed payload.
Rattle still owns the selected values. It avoids storing the selected name with
each occurrence and can record an excess single value without copying it.
None of these choices turns the connection read buffer into application storage.

The fixed operation is deliberately limited to a 200 text representation.
The writer computes request-dependent framing and Date, suppresses HEAD content
and applies the usual output checks. Register HEAD separately. The library
does not accept preframed HTTP bytes through this API.

## End-to-end results

Compare [5d97877](https://github.com/davidfowl/wirelab/tree/5d97877)
with [ca3b98a](https://github.com/davidfowl/wirelab/tree/ca3b98a).
Both consumers share an 8 KiB body budget, a four-request limit and the
same three measured operations. The specialized consumer registers two
extra, unmeasured routes to check cardinality. Thus these results include
the cost of a larger table. They do not isolate a single branch or callback.

Each of six pairs alternates order. Each fresh process serves 1,024 warmup
requests followed by 4,096 measured exchanges, with 64 requests per connection.
One loopback lane checks status, framing, content, trailer marker, Date and close.
GET / carries only Host (small), 32 unused lines (many) or one unused 4 KiB
value (wide). POST /echo checks two ordered values and returns three bytes
with Content-Length input (fixed) or chunked input plus a trailer (echo).
CPU is server process time per exchange. RSS is a post-run snapshot.
p99 includes the client. Numeric columns give separate medians. Paired CPU
is the median of six within-pair changes, so even the sign can differ from
the ratio of medians. Runs shared a machine with builds and other work.

| Server | Case | CPU µs | Paired CPU | RSS KiB | p99 µs |
|---|---|---:|---:|---:|---:|
| [C#](csharp.csv) | small | 63.72 → 62.49 | -1.4% | 51,332 → 50,858 | 471.3 → 419.1 |
| [C#](csharp.csv) | many | 67.19 → 70.57 | +6.7% | 51,364 → 50,810 | 441.5 → 584.9 |
| [C#](csharp.csv) | wide | 62.91 → 62.38 | +2.7% | 51,352 → 50,918 | 460.1 → 465.3 |
| [C#](csharp.csv) | fixed | 97.76 → 68.28 | -25.5% | 53,002 → 52,438 | 1119.0 → 602.7 |
| [C#](csharp.csv) | echo | 74.86 → 89.21 | +11.8% | 55,342 → 54,688 | 474.7 → 638.6 |
| [Blood](blood.csv) | small | 9.43 → 10.68 | +16.6% | 2,284 → 2,304 | 234.3 → 230.3 |
| [Blood](blood.csv) | many | 14.24 → 16.99 | +6.3% | 2,312 → 2,332 | 264.1 → 310.1 |
| [Blood](blood.csv) | wide | 21.32 → 19.85 | -8.6% | 2,380 → 2,402 | 332.8 → 339.6 |
| [Blood](blood.csv) | fixed | 14.71 → 15.48 | -0.6% | 2,356 → 2,376 | 327.2 → 328.6 |
| [Blood](blood.csv) | echo | 13.87 → 13.18 | +2.9% | 2,356 → 2,380 | 300.2 → 237.8 |
| [Native Rattle](native.csv) | small | 8.88 → 9.36 | -1.5% | 1,264 → 1,276 | 187.0 → 217.8 |
| [Native Rattle](native.csv) | many | 15.32 → 13.98 | -3.5% | 1,272 → 1,280 | 201.1 → 250.3 |
| [Native Rattle](native.csv) | wide | 22.82 → 19.72 | -11.4% | 1,334 → 1,344 | 322.9 → 283.1 |
| [Native Rattle](native.csv) | fixed | 10.06 → 9.85 | -0.9% | 1,268 → 1,278 | 269.6 → 206.9 |
| [Native Rattle](native.csv) | echo | 9.67 → 10.53 | +9.3% | 1,266 → 1,276 | 181.8 → 208.0 |

**Memory.** [Separate instrumented passes](alloc.csv) measured allocation
over 4,096 complete intervals between dispatches. C# went from about 286
to 198 B for a small GET, 590 to 501 B for fixed echo and 1,029 to 910 B
for chunked echo. The rustc compatibility allocator reported a 155 B
reduction for either echo and unchanged GETs. Native Rattle timing uses
a different compiler. Blood's component probe appears below. Neither a
component count nor a compatibility allocator measures native process RSS.
Median C# RSS fell by 434–654 KiB. Blood used 20–24 KiB more and
native Rattle 8–12 KiB more. Private dirty readings varied with page
sharing and should not be interpreted as retained request bytes.

**CPU.** The longer [Blood GET](blood-small.csv) and [native Rattle
echo](native-echo.csv) runs changed paired CPU from +16.6% to +0.5%
and +9.3% to +0.3%. Three of six pairs improved in each. Paired p99
changed by −0.9% and +10.0% in those longer runs. Repeat with
`--rounds 512 --cases small` or `--rounds 512 --cases echo` on CPU 3.
For [C#](csharp-post.csv), `--rounds 256 --cases echo fixed` changed
+11.8% to −2.6% on chunked echo and −25.5% to −2.0% on fixed echo.
A shared host and a single lane do not establish a general speedup.
Use this API when the ownership or field contract fits the workload.

## Controls on a single revision

[Controls.cs](Controls.cs) and [controls.py](controls.py) use
[275aceb](https://github.com/davidfowl/wirelab/tree/275aceb) in every mode.
Each sample starts a fresh process. Six blocks alternate the configuration
order and rotate the workload. One hot POST path or 63 cold entries followed
by that path exercise different table sizes. GET / is a selection miss.
The C# endpoint table has one additional entry for that GET. All measured
requests produce the same checked response across modes.

**Blood.** The [short run](controls/blood-controls.csv) compared capturing
X-Trace globally with capturing it only on selected paths. For a GET carrying
one unused 4 KiB value, paired CPU rose 4.7% with one path and 17.0% with 64.
With 32,768 requests per sample the differences narrowed to
[+1.2%](controls/wide-1.csv) and [−0.8%](controls/wide-64.csv).
Median RSS fell from 2,460 KiB to 2,352 and 2,364 KiB. Paired p99 still
rose 6.7% and 8.3%. The [native component probe](before.json) showed a
clearer tradeoff. Parsing that GET took 4,584 allocated bytes globally
and 216 with either path table. With 32 lines it took 5,112 and 216.
With no selected lines it took 216 in all modes. A linear scan still visits
cold paths. A dedicated machine and mixed traffic would help decide whether
another index pays for itself.

**C#.** [Path selection and application dispatch](controls/csharp-controls.csv)
were compared with lookup and dispatch by endpoint, then a shared limit of four,
then a local limit of two as well. All modes used the same 8 KiB ceiling and
buffer pool. One lane measures uncontended admission. For a small GET the
paired CPU deltas were −4.3%, +18.4% and −0.7% at one selected path, then
+18.3%, +1.8% and −14.0% at 64. The ordering also changed between the fixed
and chunked echoes. A second gate does more atomic work, so these reversals
do not establish a per-gate timing cost. [Allocation counts](controls/control-alloc.csv)
were 285–287 bytes for GET, 589–592 for fixed echo and 1,029–1,032 for chunked
echo across all eight configurations. Registration constructs the table and
enabled counters. A request still needs a lookup, and only enabled counters
need acquisition and release. Keep the caps a workload requires.

## Replay

Use Linux, the repository toolchains and separate clean checkouts of the bases.
The measured host used .NET SDK 11.0.101, Blood 0.0.19, Rattle 3237c1496
with Bazel 9.3.1 and rustc 1.100.1. Choose an available CPU. The native Rattle
O3 binary is a timing target built in a disposable source copy without a proof
verdict. Rustc supplies a separate compatibility check and allocation counter.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../base-5d97877
control=../base-275aceb
out=$(mktemp -d)
m=bench.representations.specialize
python -B -m "$m.build" "$base" "$out"
python -B -m "$m.build" "$base" "$out" --native
python -B -m "$m.check" "$out/after" csharp blood native rust
python -B -m bench.representations.paths.check "$out" csharp blood native rust
for engine in blood native csharp; do
  taskset -c 4 python -B -m "$m.run" "$out/before" "$out/after" --engines "$engine" --rounds 64 > "$out/$engine.csv"
done
python -B -m "$m.alloc" "$out/meter" --build "$base"
taskset -c 2 python -B -m "$m.alloc" "$out/meter" > "$out/alloc.csv"
python -B -m "$m.blood_alloc" "$control" "$out"
python -B -m "$m.controls" "$out/controls" --build "$control"
for engine in blood csharp; do
  taskset -c 4 python -B -m "$m.controls" "$out/controls" --engine "$engine"
done
for size in 0 1 64; do
  mkdir -p "$out/$size"
  ln -s "../controls/blood$size" "$out/$size/blood"
done
for size in 1 64; do
  taskset -c 4 python -B -m "$m.run" "$out/0" "$out/$size" --engines blood --cases wide --rounds 512 > "$out/controls/wide-$size.csv"
done
python -B -m "$m.report" "$out"
```

## Earlier measurements

[Initial data](initial/) retain measurements before rebasing onto 5d97877.
The general baseline was 275aceb. The first C# implementation
([hosted allocations](initial/hosted-alloc.csv), [timings](initial/hosted-csharp.csv))
added two references to the ordinary buffered application. That cost 16 bytes
when setting up a hosted application. The second build moved the borrowed field
and handler to a dedicated application class. The ordinary two-request lifetime
test returned to 756 and 844 allocated bytes per request for the three-byte
fixed and chunked inputs. One 131,073-byte chunked case varied between runs
in both directions. These hosted tests include per-connection setup.

In the initial Blood run the fixed echo used 33.1% more paired server CPU.
[Repeating it](initial/blood-fixed.csv) at 32,768 exchanges per process
reduced that to +4.6%. Use the timing command with `--rounds 512 --cases fixed`.
For the [native allocation probes](blood_alloc.py), the control and candidate
used the same field reader and exercised global versus path capture. The echo
probe counts creation of the request buffer plus copying or moving it to the
response. It excludes sockets, parser and writer. The [before](before.json)
and [after](after.json) checksums include the body length or field count.
The three-byte echo fell from 144 to 72 heap bytes and the 4 KiB echo
from 8,208 to 4,104. Both dropped from two allocations to one.
