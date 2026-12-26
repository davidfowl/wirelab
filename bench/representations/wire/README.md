# Where does the C# HTTP/1.1 reader and writer spend CPU?

[Issue #314](https://github.com/davidfowl/wirelab/issues/314) follows a GET
and a buffered echo through the [library](../../../src/csharp/Http11/Http11.csproj)
at [95e1c67](https://github.com/davidfowl/wirelab/commit/95e1c6754be2b15325c6fba3fe8d9e0e2cc515ad).
The [fixture](../../../src/csharp/Direct.csproj) stays outside the
measured assemblies. Each study includes its source, commands, raw
observations and limits. The builds disable unsafe blocks. No changes
to the shipped library.

## What should we try first?

| Stage in the exchange | Observation | Decision |
|---|---|---|
| [Chunk-size line](framing/) | For a 4 KiB chunk, one request-only conversion used 38% then 43% less CPU. Both runs favored it in every pair. | Check against real chunked uploads and compiled framing and EOF obligations. Keep response extensions separate. |
| [Request target](framing/) | Reusing the slash in GET / saved 24 managed bytes and won all 24 CPU comparisons. Other paths varied. | Check routes other than the root before adding a branch to every request. Never intern an arbitrary target. |
| [Start of a 200 reply](writer/) | One constant prefix reduced CPU 16.8% for Start and 12.5% for a three-byte echo. Large echo changed 1.2% against about 9% variation in controls. | Test the prefix through real writes and check other statuses. Keep dynamic Date and length and the existing writer lifetime. |
| [Buffered short fields](reader/) | TryBufferedLine beat both ReadLineBytes controls in 7/8 rounds on 12 bytes. The 4 KiB difference was within control variation. | Test the synchronous path at the caller, preserving the first stop, deadlines and line budget on every fallback. |
| [Field names](fields/) | Matching exact conventional spellings before case folding cut CPU 58.7% on unselected Content-Length but added 11.7% for lowercase. Moving projection ahead of validation had no clear benefit. | Keep the existing classifier until a mixed-case workload justifies extra checks. |

## What the numbers cover

[Session](../../../src/csharp/Server.cs) reads the request line, splits
the method, target and version, resolves the route and calls Field.
Field always handles protocol names even when the application selected
nothing. The [decimal comparison](https://github.com/davidfowl/wirelab/issues/312)
covers the subsequent Count call. For chunked uploads,
PayloadAvailable reads a size line before making decoded bytes available.
[DispatchAsync](../../../src/csharp/Application.cs) chooses a body plan,
serializes the envelope into the connection's ResponseBuffer and may
append content before the first transport write.

Each probe isolates part of that work. The line and field measurements
include different checks, branches and inlining opportunities. Never add
the reported times together. The CPU numbers compare alternatives
within the same driver. They exclude socket scheduling and application
work. Zero warm allocations can coexist with live pooled storage, as
the [held-write comparison](../ownership/dispatch/live/) shows.

Linux x86-64 Xeon Platinum 8573C, SDK 11.0.101, runtime 11.0.1, Release,
one logical .NET processor with tiering off. The measurement processes
took turns on CPU 4 under a shared lock. Compilers on other CPUs shared
the host and its CPU quota. The writer and field runs compare fresh
processes. The line and framing drivers rotate cases within a process.
Each section specifies the controls and denominators.

Run the recording checks from the root. They verify the checked-in
measurements and do not impose a timing threshold on other machines.

```sh
source env.sh
python -B -m unittest bench.representations.wire.test_samples
```
