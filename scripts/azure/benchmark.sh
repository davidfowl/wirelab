#!/usr/bin/env bash
# One disposable VM per soak server or comparison machine.
set -euo pipefail
case ${WORKLOAD:?} in
  compare|sendfile|profile) ;;
  nightly-csharp|soak-csharp) server='C#' ;;
  nightly-blood|soak-blood) server=Blood ;;
  soak-aot) server='C# AOT' ;;
  soak-rattle) server=Rattle ;;
  soak-kestrel) server=Kestrel ;;
  soak-go) server=Go ;;
  *) echo "Unknown benchmark" >&2; exit 2 ;;
esac
if [[ $WORKLOAD == soak-* ]]; then
  [[ ${HOURS:-} =~ ^[145]$ ]] || { echo "Expected 1, 4 or 5 hours" >&2; exit 2; }
elif [[ -n ${HOURS:-} ]]; then
  echo "Hours apply only to long soaks" >&2
  exit 2
fi

machine=${RESULTS:?}/machine.txt
echo "workload=$WORKLOAD hours=${HOURS:-}" >> "$machine"
case $WORKLOAD in
  compare|sendfile|profile|soak-rattle)
    source scripts/azure/tools.sh rattle
    # bench.soak.hour also accepts rustc builds. Require the native verdict here.
    target=store
    if [[ $WORKLOAD == soak-rattle ]]; then target=soak; fi
    (
      cd src/rattle
      bazel build --lockfile_mode=error ":$target"
      test -x "bazel-bin/$target"
      test -s "bazel-bin/$target"
      cmp "bazel-bin/$target" "bazel-bin/$target.verdict"
      sha256sum "bazel-bin/$target" "bazel-bin/$target.verdict" >> "$machine"
    )
    ;;
  *) source scripts/azure/tools.sh ;;
esac
{
  grep MemTotal /proc/meminfo
  grep PRETTY_NAME /etc/os-release
  python3 --version
  dotnet --list-runtimes
} >> "$machine"

case $WORKLOAD in
  compare|sendfile)
    python3 -B -m unittest bench.scale.test_summary
    build=$(mktemp -d)
    # The verifier owns the checkout, including the empty submodule directory.
    git config --system --add safe.directory "$PWD/comparison/sources/nginx"
    scripts/ci/benchmark.sh "$build"
    # Allow the 1000-open case, including the server's spare connections.
    ulimit -Sn 8192
    {
      go version
      node --version
      sha256sum "$build/go-origin" "$build/nginx/objs/nginx" src/c/bin/listener comparison/boundary/blood/store
    } >> "$machine"
    run() {
      python3 -m bench.scale.run --aot --c17 src/c/bin/listener \
        --go-origin "$build/go-origin" --nginx "$build/nginx/objs/nginx" "${@:2}" > "$RESULTS/$1.csv"
    }
    steal() { awk '/^cpu /{print $9, $2+$3+$4+$5+$6+$7+$8+$9}' /proc/stat; }
    echo "steal, total ticks before: $(steal)" >> "$machine"
    if [[ $WORKLOAD == sendfile ]]; then
      only=()
      for name in nginx 'nginx copy' Rattle Blood 'C# AOT' 'C# file' 'Blood file' 'Rattle file' C17; do
        only+=(--server "$name")
      done
      run warm-medium --trials 5 --warmup 50000 --case "64 KiB" "${only[@]}"
      run warm-large --trials 5 --warmup 10000 --case "1 MiB" "${only[@]}"
    else
      run warm-small --trials 5 --warmup 500000 --case "3 B" --case "64 KiB" --case "100 open" --case "1000 open" --case browser
      run warm-large --trials 5 --warmup 20000 --case "1 MiB"
      run cold --trials 3
    fi
    echo "steal, total ticks after: $(steal)" >> "$machine"
    python3 -m bench.scale.summary "$RESULTS" > "$RESULTS/summary.md"
    exit 0
    ;;
  profile)
    apt-get -o DPkg::Lock::Timeout=300 install -y -qq "linux-tools-$(uname -r)" || echo 'No perf for this kernel'
    build=$(mktemp -d)
    rustc --edition=2024 --cap-lints allow -O --crate-type rlib --crate-name http11 src/rattle/src/lib.rs -o "$build/libhttp11.rlib"
    rustc --edition=2024 --cap-lints allow -O --extern "http11=$build/libhttp11.rlib" src/rattle/examples/store.rs -o "$build/store"
    sha256sum "$build/store" >> "$machine"
    profile() {
      echo "=== $1 bytes ${2:-}"
      SIZE=$1 CASE=${2:-} python3 -B -m bench.scale.profile native src/rattle/bazel-bin/store 18931
      SIZE=$1 CASE=${2:-} python3 -B -m bench.scale.profile rustc "$build/store" 18932
    }
    {
      profile 1048576
      profile 3
      profile 3 browser
    } > "$RESULTS/profile.txt"
    exit 0
    ;;
esac

unset MALLOC_ARENA_MAX
case $server in
  'C#')
    dotnet build bench/soak/csharp -c Release
    sha256sum bench/soak/csharp/bin/Release/net11.0/{Probe,Http11}.dll >> "$machine"
    ;;
  'C# AOT')
    dotnet publish bench/soak/csharp -c Release -r linux-x64 -p:PublishAot=true -o bench/soak/csharp/bin/aot
    sha256sum bench/soak/csharp/bin/aot/Probe >> "$machine"
    ;;
  Blood)
    (cd bench/soak/blood && blood build -o soak)
    sha256sum bench/soak/blood/soak >> "$machine"
    if [[ $WORKLOAD == soak-blood ]]; then export MALLOC_ARENA_MAX=1; fi
    ;;
  Kestrel)
    dotnet build bench/soak/peers/kestrel -c Release
    sha256sum bench/soak/peers/kestrel/bin/Release/net11.0/Kestrel.dll >> "$machine"
    ;;
  Go)
    (cd bench/soak/peers/go && go build -o soak main.go)
    go version >> "$machine"
    sha256sum bench/soak/peers/go/soak >> "$machine"
    ;;
esac
# Both drivers flush completed periods even when a later period fails.
if [[ $WORKLOAD == nightly-* ]]; then
  python3 -B -m unittest bench.soak.test_nightly
  timeout 20m python3 -u -m bench.soak.nightly "$server" "$RESULTS/periods.csv"
else
  python3 -u -m bench.soak.hour "$server" "$RESULTS/periods.csv" --periods "$((HOURS * 120))"
fi
