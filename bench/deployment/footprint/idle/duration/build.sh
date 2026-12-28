#!/usr/bin/env bash
set -euo pipefail
umask 077
out=$(realpath "${1:?fresh output directory}")
pin=90329ad4a6529c8af811299b0943bd151653144e
for arm in stock control; do
    tree="$out/tree-$arm"
    mkdir "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    app="$tree/comparison/boundary/csharp"
    cp "$(dirname "$0")/Observation.cs" "$app/"
    python -B - "$tree" "$arm" <<'PY'
from pathlib import Path
import sys

tree = Path(sys.argv[1])
def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError("check pinned source")
    path.write_text(source.replace(old, new))

replace(tree / "comparison/boundary/csharp/Program.cs",
        "await HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(Handle(request)));",
        """var listening = HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(Handle(request)));
var observer = new Observation();
while (Console.ReadLine() is { } command) Console.WriteLine(observer.Sample(command));
await listening;""")
if sys.argv[2] == "control":
    # Remove only WatchedStream's empty readiness wait in the private control.
    replace(tree / "src/csharp/Wire.cs", "transport is NetworkStream or WatchedStream)",
            "transport is NetworkStream)")
PY
    dotnet publish "$app" -c Release --disable-build-servers -o "$out/$arm"
done
