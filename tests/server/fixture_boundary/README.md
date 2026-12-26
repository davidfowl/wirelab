# Does the C# library contain the test origin’s body modes?

[Issue #269](https://github.com/davidfowl/wirelab/issues/269) concerns
the code shipped to applications. Inspect both internal and public
metadata in the built library. Run from the repository root with .NET 11.

```sh
dotnet build src/csharp/Http11 -c Release
dotnet run -c Release --project tests/server/fixture_boundary -- \
  src/csharp/Http11/bin/Release/net11.0/Http11.dll
```

The [check](Program.cs) rejects types named `Fixture*`, the old
`ServerApplication.OpenBodyStreamAsync` and `ServerApplication.HandoffAsync`
hooks, and any `BodyHandling` enum other than `Buffer` and `Pull`.
It also accepts a build without that enum. The client has a separate
handoff method. This checks known metadata names. Renamed logic can
escape it. [Public handler tests](../../library/) check wire behavior.

## Negative control

Build the [previous library](https://github.com/davidfowl/wirelab/commit/5797e8e3)
separately. The final command should exit 1 and report the old enum and
both server hooks. A failed build is inconclusive.

```sh
before=$(mktemp -d)
git archive 5797e8e3 src/csharp | tar -x -C "$before"
dotnet build "$before/src/csharp/Http11" -c Release
dotnet run -c Release --project tests/server/fixture_boundary -- \
  "$before/src/csharp/Http11/bin/Release/net11.0/Http11.dll"
```
