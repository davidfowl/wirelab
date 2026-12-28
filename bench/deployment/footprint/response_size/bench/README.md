# How much does constructing one response allocate?

Each invocation returns a fresh 200 response for the same three-byte
body. The input memory and callbacks are shared. The text factory also
creates its default Content-Type header. No body is produced or sent.

Use the [same BenchmarkDotNet version](../../../../dotnet/) for both
Release JIT libraries. From the repository root, after building the pair,
run each in a fresh directory.

```bash
source env.sh
d=bench/deployment/footprint/response_size/bench
pair="$work/pair"
out=$(mktemp -d)
bash "$d/run.sh" "$pair/stock/jit/Http11.dll" "$out/stock" --job short --iterationTime 200
bash "$d/run.sh" "$pair/scratch/jit/Http11.dll" "$out/scratch" --job short --iterationTime 200
python -B -m bench.deployment.footprint.response_size.report "$pair" "$out" > "$out/samples.csv"
```

Read the **Allocated** column in each launch's
`BenchmarkDotNet.Artifacts/results/`. This is managed allocation per
factory call. Use the socket tests for end-to-end CPU and process memory.

The first attempt used the library type in the benchmark method
signatures. The generated runner lacked that direct assembly reference
and failed with CS0012 before running a case. Returning the same class
instance as `object` lets the runner consume it without boxing. The
launcher compares the local copy of the library with the input DLL.
The extractor checks the DLL hash against the paced run and requires
three observations of each of the four methods.

The [samples](samples.csv) retain the three measured times in ns per
call and the allocation per call from each short job. The timing
columns are elapsed time. We ran stock first and compact second, one
launch each. Use these samples to check the size change. They give
little evidence about the relative speed of the factories.
