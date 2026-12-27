#!/usr/bin/env bash
# Carries out the workload model's plan against real HTTP servers and checks
# each verdict. Needs vigil/bin/vigil, bin/vigil-http here, a C compiler and
# Go. Uses ports 18180 to 18183 on 127.0.0.1; run it under tools/netns.py when
# other checks may be listening.
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true; rm -rf "$work"' EXIT

../src/c/build.sh app
(cd drivers/http/gosrv && go build -o "$work/gosrv" .)

serve() { "$@" > /dev/null 2>&1 & pids+=($!); sleep 0.5; }

# verdict STATUS TEXT SCENARIO SEED PORT: plan, drive, judge. STATUS is judge's
# exit status, and TEXT a line its output or the driver's notes must contain.
verdict() {
  local status=$1 text=$2 scenario=$3 seed=$4 port=$5 got=0
  bin/vigil plan models/workload.vigil --scenario "$scenario" --seed "$seed" > "$work/plan"
  drivers/http/bin/vigil-http "$work/plan" --port "$port" > "$work/trace" 2> "$work/out"
  bin/vigil judge models/workload.vigil "$work/trace" --unit ns >> "$work/out" 2>&1 || got=$?
  if [[ $got != "$status" ]] || ! grep -qF -- "$text" "$work/out"; then
    echo "FAIL: scenario $scenario seed $seed port $port (exit $got, wanted $status and: $text)"; cat "$work/out"; exit 1
  fi
  echo "ok   port $port, scenario $scenario, seed $seed: $text"
}

serve ../src/c/bin/example 18180
serve "$work/gosrv" 18181
serve "$work/gosrv" 18182 150       # every handler takes 150 ms
serve "$work/gosrv" 18183 0 100     # idle connections close after 100 ms

for seed in 0 1 2; do
  verdict 0 "every property holds" 1 $seed 18180
  verdict 0 "every property holds" 1 $seed 18181
done
verdict 0 "status 200: 586 replies" 1 0 18180
verdict 1 "✗ answered: 586 times" 1 0 18182
verdict 1 "✗ every_request_answered" 3 0 18183
verdict 1 "requests met a closed connection" 3 0 18183
verdict 0 "every property holds" 3 0 18181

got=0
drivers/http/bin/vigil-http "$work/plan" --port 18199 > /dev/null 2> "$work/out" || got=$?
[[ $got == 2 ]] && grep -qF "is a server listening there" "$work/out" || { echo "FAIL: a missing server"; exit 1; }
echo "ok   a missing server is reported"
