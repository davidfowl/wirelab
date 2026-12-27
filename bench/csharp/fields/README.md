# How much does normalizing field names cost?

See [adjacent field reuse](neighbor/) for complete field collection and hosted CPU on repeated and distinct names.

[Server.cs](../../../src/csharp/Server.cs) used to copy the name into a substring and then call `ToLowerInvariant`. Mixed-case input could leave two strings for one name. Both the client and server use this reader. The original measurement below covered reuse of the canonical Host spelling and folding other ASCII tokens directly into their final string with `Ascii.ToLower`. The [follow-up](../../dotnet/field-names) measures eleven fixed names and a span-based scan of Transfer-Encoding. The raw line and the field value still have separate storage.

The order matters. [RFC 9110 §5.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.1) permits case-insensitive names. That permission ends at the colon. [These checks](../../../tests/library/csharp/FieldNameChecks.cs) exercise all 16 Host spellings, repeated fields, mixed-case values and an opaque high byte. They substitute every byte except the colon inside a name at two read widths. The server must reject invalid names. Both APIs must deliver valid names and values in order.

[Lean](../../../lean/FieldValue.lean) proves agreement with the earlier normalization model for arbitrary ASCII names, values and lists of known spellings. The proof assumes the split, token validation, exact comparison and behavior of the ASCII primitives. It also assumes that each lookup returns the same spelling it matched. It does not verify the BCL. We changed exact Host equality to prefix matching in both the model and a temporary .NET build. [The control](../../../evidence/check-buffered-line.py) rejected both changes. A valid `Host-X` following `Host` became a duplicate Host in the altered build.

## Paired .NET 11 results

[Eight pairs](fields.csv) against [a94a309](https://github.com/davidfowl/wirelab/commit/a94a309) in alternating order. Each point covers 32,768 measured requests after 2,048 warmups. The probe checks the same input, ordered fields, response bytes and write counts. It runs in process with synchronous stream completions and tiering disabled. CPU includes the driver. Allocation covers all managed bytes on that thread.

| Input | Before B/request | After B/request | Saved B/request | Median CPU µs before → after | Pairs using less CPU |
|---|---:|---:|---:|---:|---:|
| Small GET | 1,016.75 | 952.75 | 64 | 2.21 → 2.08 | 6/8 |
| One 4,096-byte field | 17,528.75 | 17,432.75 | 96 | 5.96 → 6.91 | 3/8 |
| Fifty additional fields | 11,032.75 | 9,368.75 | 1,664 | 12.75 → 11.11 | 6/8 |
| Small GET one byte per read | 992.75 | 928.75 | 64 | 3.31 → 2.98 | 6/8 |

All 32 allocation comparisons improved. Savings came entirely from the receive phase. **CPU was mixed.** The wide case had a worse median. Its ranges overlapped at 4.78–8.65 µs before and 4.81–11.71 µs after. Keep this case in the next experiment. It spends most of its allocation on the raw line and value.

[Six socket pairs](socket.csv) with normal runtime settings used 2,048 warmup requests and 8,192 measured small GETs each. Median server CPU went from 133.75 to 117.67 µs/request, p99 from 576.6 to 440.4 µs and peak RSS from 48,808 to 48,120 KiB. CPU improved in four pairs. The ranges overlapped. These runs support an allocation reduction. They leave the [small response CPU question](https://github.com/davidfowl/wirelab/issues/5) open.

## How do the seven servers compare now?

5 trials per server, 2,048 warmup and 8,192 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kestrel | 315.6 [250.1–374.3] | 128.9 | 47.64 | 64.91 | 68.72 | 3,932 | 150.3 | 1,639.2 |
| Go | 90.9 [67.1–155.1] | 81.4 | 6.16 | 11.62 | 12.66 | 9,103 | 68.6 | 669.0 |
| Node | 63.3 [52.3–68.2] | 74.9 | 38.27 | 50.42 | 52.34 | 11,721 | 61.3 | 450.4 |
| nginx | 16.8 [12.3–27.9] | 34.0 | 1.97 | 1.97 | 1.97 | 20,721 | 39.3 | 186.6 |
| C# | 136.7 [117.7–150.5] | 128.9 | 27.68 | 35.17 | 46.88 | 9,853 | 65.8 | 529.5 |
| Blood | 21.8 [20.2–24.9] | 44.4 | 2.02 | 2.17 | 2.17 | 19,310 | 28.2 | 269.8 |
| Rattle | 18.1 [16.3–23.9] | 37.1 | 0.75 | 1.14 | 1.14 | 19,520 | 28.5 | 254.7 |

[All 35 trials](engines.csv) cover 286,720 validated responses. nginx had the lowest median CPU and p99. Native Rattle had the lowest median peak RSS. Both Rattle and Blood overlapped the nginx CPU range. C# beat the Kestrel example on this path and consumed substantially more CPU than nginx. The project libraries and production applications differ in scheduling, routing and generated fields. A single outstanding GET with three bytes of content tells us little about overload, large streams, clients or deployment security.

We used the [same workload and process accounting](../../LIBRARY.md#what-the-numbers-count) on shared Linux 6.18.64, AMD EPYC 9V74, a four-CPU quota, CPython 3.12.14, .NET SDK 11.0.101 and runtime 11.0.1, Go 1.27.5, Node 24.22.3 and nginx 1.31.12. The reference origins and Blood and Rattle stores were prebuilt development artifacts. Rattle's executable matched its native verdict. The .NET library matched across the new probe, store and public examples. Use within-run comparisons. The older seven-server run is a different sample.

## Reproduce

Build the [comparison origins](../../../comparison/boundary#reproduce-the-run) and set `out` as in that guide. From the project root run the following with the same SDK on both sides.

```sh
source env.sh
tmp=$(mktemp -d)
git archive a94a309 global.json src/csharp bench/csharp comparison/boundary/csharp | tar -x -C "$tmp"
dotnet build "$tmp/bench/csharp" -c Release -o "$tmp/before"
dotnet build "$tmp/comparison/boundary/csharp" -c Release -o "$tmp/before"
dotnet build bench/csharp -c Release
dotnet build comparison/boundary/csharp -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll field-names
python evidence/check-buffered-line.py
python -m bench.allocations "$tmp/before" --rounds 512 --trials 8 > "$tmp/fields.csv"
python -m bench.allocations "$tmp/before" --socket --trials 6 > "$tmp/socket.csv"
python -m bench.library --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" --trials 5 > "$tmp/engines.csv"
python -m bench.report "$tmp/engines.csv"
```
