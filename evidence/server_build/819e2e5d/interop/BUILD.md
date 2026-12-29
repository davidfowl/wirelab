# Interoperability at server RC1

The interop tree used source from WireLab 819e2e5d66ccda912ffbd5668a054c409a16862b. Server programs were copied from the first candidate build for each language. Copy the C# output directories for examples/csharp, tests/library/csharp and comparison/boundary/csharp. Copy examples/blood/hello, tests/library/blood/checks and comparison/boundary/blood/store. Copy the Rattle hello, handler_checks, store, client_example and wire targets and their matching .verdict files. Run from the isolated tree. Set `feed` to the local .NET package source, `GOCACHE` to a writable path and `TLC_JAR` to the pinned `tla2tools.jar`. The [versions](toolchains.txt) include its digest.

```sh
rev=819e2e5d66ccda912ffbd5668a054c409a16862b
export DOTNET_PROCESSOR_COUNT=2
mkdir -p peers
for project in examples/client/csharp src/csharp comparison/boundary/kestrel
do
    dotnet build "$project" -c Release -v:q --disable-build-servers \
        -p:UseAppHost=false -p:SourceRevisionId="$rev" -p:RestoreSources="$feed" \
        -p:PathMap="$PWD=/_/wirelab"
done
for project in examples/csharp tests/library/csharp comparison/boundary/csharp
do
    cmp "$project/bin/Release/net11.0/Http11.dll" examples/client/csharp/bin/Release/net11.0/Http11.dll
done
(cd examples/client/blood && blood check && blood lint && blood build -o client)
(cd src/blood && blood check && blood lint && blood build -o wire)
export GOMAXPROCS=2
go build -trimpath -o peers/go-proxy comparison/upgrade/proxy.go
go build -o peers/go-origin comparison/boundary/origin.go
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$PWD/peers/nginx"
```

The nginx source may be any local checkout containing 52f869bc2629281372a8cf5756881d467afec23b. The Go origin uses the source path in its build and may differ in another directory. The client fixture src/csharp/Direct.csproj compiles source directly. The public .NET client and three C# server applications load matching Http11.dll assemblies.

The test runner created a private loopback-only network namespace for each suite. Assertions were enabled. The client, trailer and handoff checks used the ordinary application loops from the pinned modules. The local invalid-input controls and separate policy suites were excluded. No source edits were made. CONNECT used the stock comparison and the result matched comparison/connect/results.csv byte for byte. Upgrade used three trials per combination. The independent FIN control ran once per proxy. Early half-close rows are observations. Only the counted mode requires the whole echo.

The public pair tests use three clients and three Hello servers. Each client also exercised three trailer handlers with 0, 1 and 3 trailers in separate uploads. The direct handoff log includes both the library handlers and separate direct fixtures.

| Ports | Application |
|---|---|
| 18092, 18094, 18095 | Rattle, C#, Blood direct fixtures |
| 18093, 18096, 18097 | C#, Rattle, Blood public handoff handlers |

The client replay preserves the response bytes from each origin. It supplies those responses to local clients over a separate loopback connection. The original servers did not receive the client requests in the replay phase. Socket writes may be coalesced. The nginx comparison cannot observe whether request trailers reached an application. The proxy logs establish downstream identity and order. They cannot establish upstream pipelining.

## Replay the positive application paths

These commands select the application loops from the frozen revision. They do not run the entirety of each test module. The digest file includes each application, the Rattle verdicts, configured runtime files, comparison executables and the Node adapter. Each suite checked its inputs before and after the run. Use `sha256sum -c SHA256SUMS` from the test tree with a copy of this manifest to check the exact files. Rebuilds on another machine can produce different digests, particularly for the comparison programs.

```bash
set -euo pipefail
export DOTNET_PROCESSOR_COUNT=2 PYTHONDONTWRITEBYTECODE=1
export RATTLE_EXE=src/rattle/bazel-bin/wire RATTLE_EXAMPLE=src/rattle/bazel-bin/hello
nginx="$PWD/peers/nginx/objs/nginx"
mkdir -p raw
for name in hello handler_checks store client_example wire
do
    cmp "src/rattle/bazel-bin/$name" "src/rattle/bazel-bin/$name.verdict"
done
isolated() {
    python -B tools/netns.py python -B -u "$@"
}
{ printf '%s\n' 'from tests.library.clients import *' 'if __debug__:' '    names = list(CLIENTS)'
  sed -n '/^    for origin in names:/,$p' tests/library/clients.py
} | isolated - >raw/clients.log 2>&1
{ printf '%s\n' 'from tests.library.upload_trailers import *' 'if __debug__:' '    chosen = STREAMING'
  sed -n '/^    from tests.library.duplex import host/,$p' tests/library/upload_trailers.py
} | isolated - >raw/upload_trailers.log 2>&1
{ printf '%s\n' 'from tests.library.handoff import *' 'if __debug__:' '    clients = CLIENTS'
  sed -n '/^    public = /,$p' tests/library/handoff.py
} | isolated - >raw/handoff.log 2>&1
isolated -m comparison.connect.run --nginx "$nginx" >raw/connect.csv 2>raw/connect.log
diff -u comparison/connect/results.csv raw/connect.csv
isolated -m comparison.upgrade.run --nginx "$nginx" --go-proxy "$PWD/peers/go-proxy" --trials 3 >raw/upgrade.csv 2>raw/upgrade.log
isolated comparison/boundary/run.py --go-origin "$PWD/peers/go-origin" --nginx "$nginx" \
    --include-libraries --histories --offers --replay-clients >raw/boundary.log 2>&1
```
