#!/usr/bin/env bash
# Build Rattle's programs with rustc where the native build would leave them, for a
# machine without the native compiler. They carry no verdict: rustc skips the contracts.
# A native build that is already there is left alone.
set -euo pipefail
cd "$(dirname "$0")/../../src/rattle"
if [[ -L bazel-bin ]]; then
  echo 'A native Rattle build is already here.'
  exit
fi
mkdir -p bazel-bin
rust=(rustc --edition=2024 -A dead_code -A deprecated -O)
"${rust[@]}" --crate-type rlib --crate-name http11 src/lib.rs -o bazel-bin/libhttp11.rlib
"${rust[@]}" src/main.rs -o bazel-bin/wire
for source in examples/{hello,store,client_example,live} checks/{activation,duplex_progress,files,framing_marks,shutdown_marks,soak}; do
  "${rust[@]}" --extern http11=bazel-bin/libhttp11.rlib "$source.rs" -o "bazel-bin/${source##*/}"
done
"${rust[@]}" --extern http11=bazel-bin/libhttp11.rlib checks/handler.rs -o bazel-bin/handler_checks
# HTTPS is an option. src/tls/one-object.sh makes its archive, if the caller wants it.
if [[ -f tls/libhttp11_tls_only.a ]]; then
  "${rust[@]}" --crate-type rlib --crate-name http11_tls_safe -L tls -l static=http11_tls_only tls/safe.rs -o bazel-bin/libhttp11_tls_safe.rlib
  "${rust[@]}" --crate-type rlib --crate-name http11_tls -L bazel-bin --extern http11=bazel-bin/libhttp11.rlib \
    --extern http11_tls_safe=bazel-bin/libhttp11_tls_safe.rlib tls/src/lib.rs -o bazel-bin/libhttp11_tls.rlib
  "${rust[@]}" -L bazel-bin --extern http11=bazel-bin/libhttp11.rlib --extern http11_tls=bazel-bin/libhttp11_tls.rlib \
    checks/tls.rs -o bazel-bin/tls_checks
fi
