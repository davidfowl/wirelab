#!/usr/bin/env bash
# Independent shared-limit and busy-client checks on this dispatch's main.
set -euo pipefail
[[ $REVISION == "$HARNESS" ]]
source scripts/azure/tools.sh blood
[[ $(git rev-parse HEAD) == "$HARNESS" ]]
python3 --version >> "$RESULTS/machine.txt"

package=tests.server.admission.qualification
python3 -B -m unittest "$package.test_progress" "$package.test_aggregate"
status=0
servers=()
if dotnet build examples/csharp -c Release && dotnet build tests/library/csharp -c Release; then
  servers+=(csharp)
else
  status=$?
fi
if (cd examples/blood && blood build -o hello) && (cd tests/library/blood && blood build -o checks); then
  servers+=(blood)
else
  status=$?
fi

loopback=(python3 -B tools/netns.py python3 -B -m)
for server in "${servers[@]}"; do
  "${loopback[@]}" "$package.aggregate" "$server" "$RESULTS/$server.json" || status=$?
done

# Only a compatibility check. The candidate workflow separately exercises
# the native Rattle adapter and requires the matching verdict.
build=$(mktemp -d)
if rustc --edition=2024 --crate-name http11 --crate-type rlib src/rattle/src/lib.rs -o "$build/libhttp11.rlib" &&
   rustc --edition=2024 --extern http11="$build/libhttp11.rlib" src/rattle/checks/handler.rs -o "$build/checks"; then
  "${loopback[@]}" "$package.aggregate" rattle-compat "$RESULTS/rattle-compat.json" \
    --compat "$build/checks" || status=$?
else
  status=$?
fi

for server in "${servers[@]}"; do
  # The progress recorder uses GITHUB_SHA for the revision in its JSONL header.
  GITHUB_SHA="$HARNESS" timeout -k 5s 1m python3 -B -m "$package.progress" \
    "$server" "$RESULTS/$server.jsonl" || status=$?
done
if (( status == 0 )); then
  for report in "$RESULTS"/{csharp,blood,rattle-compat}.json "$RESULTS"/{csharp,blood}.jsonl; do
    [[ -s $report ]] || { echo "Missing $report" >&2; exit 1; }
  done
fi
exit "$status"
