[BenchmarkDotNet](../) / [#296](https://github.com/davidfowl/wirelab/issues/296)

# What stays rented while a chunk waits?

The [test transport](../../../tests/library/csharp/AsyncResponseChecks.cs)
pauses 1,000 independent connections at their first chunk size line, `b\r\n`.
It checks that every write is pending, sums the lengths of distinct backing
arrays, releases the writes and verifies every response including the final
zero chunk. It also checks that the suffix reuses the size line's CRLF.

| C# build | Distinct arrays | Bytes per array | Total bytes held |
| --- | ---: | ---: | ---: |
| 01cef42a | 1,000 | 8,192 | 8,192,000 |
| Smaller first rent | 1,000 | 16 | 16,000 |

The [writer](../../../src/csharp/ResponseBuffer.cs) requests ten bytes
for up to eight hexadecimal digits and CRLF under RFC 9112 §7.1.
The .NET 11 pool supplied 16. The count excludes object headers, payloads,
idle pool storage and all other process memory. It says nothing about RSS
on fixed-length GETs. A previous generated chunk can leave a larger array
available. Generating a chunk after a borrowed one may require another rent.

## Did immediate writes get faster?

Inconclusive. The [benchmark](../BorrowedChunkBenchmarks.cs) serves 64 GETs
per connection with inline transport completions and checks the wire bytes.
Borrowed and generated each send 1 KiB. Mixed sends both, borrowed first.
Every case measured 337 managed bytes per request. Borrowed time rose
from 1,222 to 1,283 ns in the first pair and fell from 1,360 to 1,340 ns
in the reversed pair. [All trials](trials.csv) retain all five raw elapsed
measurements per request alongside BenchmarkDotNet's filtered statistics.
These timings exclude socket waits and do not measure CPU time.

## Repeat from the repository root

Use Bash at the commit that introduced this page. The recorded run used
Linux x86-64, SDK 11.0.101, runtime 11.0.1 and CPU 0. Select an available
CPU on your host. Both launches of each library use the same driver.

```bash
source env.sh
set -eo pipefail
work=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=2
for version in before after; do
  mkdir "$work/$version"
  git archive HEAD src/csharp tests/library/csharp bench/dotnet bench/csharp \
    Directory.Build.props global.json | tar xf - -C "$work/$version"
done
git archive 01cef42a src/csharp | tar xf - -C "$work/before"
for version in before after; do
  (
    cd "$work/$version"
    for project in tests/library/csharp bench/dotnet; do
      dotnet build "$project" -c Release -p:UseAppHost=false -p:PathMap="$PWD=/_/wirelab"
    done
    DOTNET_PROCESSOR_COUNT=4 dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll borrowed-prefix
  )
done
bin=bench/dotnet/bin/Release/net11.0
cp "$work/after/$bin"/Http11.Benchmarks.{dll,pdb} "$work/before/$bin/"
n=0
for version in before after after before; do
  n=$((n+1))
  (
    cd "$work/$version/$bin"
    sha256sum Http11.Benchmarks.dll Http11.dll
    taskset -c 0 dotnet Http11.Benchmarks.dll --filter '*BorrowedChunkBenchmarks*' \
      --inProcess --warmupCount 3 --iterationCount 5 --iterationTime 150 \
      --exporters json --artifacts "$work/run$n"
  )
done
```

The separate `async-response` regression fails on 01cef42a with an 8,192-byte
array. It checks cancellation and the transition to generated writes too.

| Recorded binary | SHA-256 |
| --- | --- |
| Driver | `2a7014b031c8297ef16216295e94152f864b21a808315733d0008d16d7af10c3` |
| Library before | `f7059f5db6455e87c1e9879fb694c940977e60fae42aa00eb53389074d5056d5` |
| Library after | `2f290ef9d0fee61f095974af9b5b4eb001355c958b704405ca11d52fb9eba439` |
