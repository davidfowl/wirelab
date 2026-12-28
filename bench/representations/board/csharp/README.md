# Task board on .NET 11 Native AOT

[Issue #399](https://github.com/davidfowl/wirelab/issues/399) ·
[Earlier read-only workload](../../../deployment/footprint/board/) ·
[Application change](../../../deployment/footprint/board/cache.patch)

The [build](build.sh) exports the example and HTTP library together at
[c4cd58e9](https://github.com/davidfowl/wirelab/commit/c4cd58e95999fa740bac07f7a85496121369bca1).
The example tree is identical to the one at 94f36137 in the earlier
study. The library has changed, so each comparison uses fresh binaries.
Both ordinary builds accept an explicit connection limit.

The cached build applies the original patch from c5d9d2f4. A successful
PUT prepares the 200 and 304 responses under the board lock, even if
the revision receives no reads. This can cost extra allocations on a
write-heavy workload. The experiment also indexes the request headers
instead of using the original enumerator. Any measured delta includes
both changes. The change leaves parsing, body and trailer completion,
condition evaluation, revision order, framing and admission to their
existing code. The application must leave every published response,
its lists and its backing bytes untouched. A later PUT replaces the
entry and in-flight readers can still hold the old one.

## Rebuild

Run from the repository root. The measurements use Linux x64, .NET SDK
11.0.101, runtime 11.0.1, server GC and invariant globalization.
Each build checks the native compiler arguments and copies its input
assemblies for local verification. The executable is
`$out/$arm-$kind/app/Apps PORT MAX_CONNECTIONS`.

```bash
set -eu
source env.sh
umask 077
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
for kind in ordinary probe; do
    for arm in stock cached; do
        bash bench/representations/board/csharp/build.sh "$out" "$arm" "$kind"
        cmp "$out/stock-ordinary/Http11.dll" "$out/$arm-$kind/Http11.dll"
    done
done
```

## Probe protocol

Only the probe builds accept stdin commands. Send one line containing
`sample` for a reading or `collect` for a reading after two blocking
compacting full collections with a finalizer wait in between. Each
command writes one line of space-separated counters, compatible with
[the existing counter reader](../../../deployment/footprint/run.py).

```text
allocatedBytes usedBytes lastCommittedBytes gen0 gen1 gen2 processorCount serverGC
```

Use differences in process-wide allocated bytes between samples for
allocation cost. The managed estimate before collection includes
unreachable objects. After collection it estimates retained data across
the process, including the observer. The commit figure is from the last
completed collection. None of these counters measures resident pages.
Use ordinary processes for timing and resident memory. Keep all binaries
and diagnostic outputs outside the repository.
