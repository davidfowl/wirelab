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
```

Read the **Allocated** column in each launch's
`BenchmarkDotNet.Artifacts/results/`. This is managed allocation per
factory call. Use the socket tests for end-to-end CPU and process memory.
