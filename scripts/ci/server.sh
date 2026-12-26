#!/usr/bin/env bash
# From the repository root with just the requested compiler on PATH.
set -euo pipefail
case "$1" in
  csharp)
    dotnet build examples/csharp -c Release
    dotnet build tests/library/csharp -c Release
    dotnet run -c Release --project tests/server/fixture_boundary -- \
      src/csharp/Http11/bin/Release/net11.0/Http11.dll
    hello=(dotnet examples/csharp/bin/Release/net11.0/Example.dll)
    checks=(dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll)
    ;;
  blood)
    (cd examples/blood && blood build -o hello)
    (cd tests/library/blood && blood build -o checks)
    hello=(examples/blood/hello)
    checks=(tests/library/blood/checks)
    ;;
  rattle)
    echo 'Rattle source compatibility only. Native Bazel targets and contracts untested.'
    rustc --version
    build=$(mktemp -d)
    rustc --edition=2024 --crate-name http11 --crate-type rlib src/rattle/src/lib.rs -o "$build/libhttp11.rlib"
    rustc --edition=2024 --extern http11="$build/libhttp11.rlib" src/rattle/examples/hello.rs -o "$build/hello"
    rustc --edition=2024 --extern http11="$build/libhttp11.rlib" src/rattle/checks/handler.rs -o "$build/checks"
    export RATTLE_EXAMPLE="$build/hello"
    hello=("$build/hello")
    checks=("$build/checks")
    ;;
  *) exit 2 ;;
esac

python3 -B -m tests.library.consumers "$1"
python3 -B conformance/run.py server -- "${hello[@]}"
python3 -B conformance/run.py storage -- "${hello[@]}"
python3 -B conformance/run.py stream -- "${checks[@]}"
python3 -B conformance/run.py admission -- "${checks[@]}"
