#!/usr/bin/env bash
# Drives real HTTP servers with the workload model and checks each verdict.
# Needs bin/vigil and Go. If WIRELAB_C_SERVER names the C17 example server
# (src/c/bin/example in the WireLab repository), that is driven too.
# Uses ports 18180 to 18183 on 127.0.0.1.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true; rm -rf "$work"' EXIT

(cd fixtures/gosrv && go build -o "$work/gosrv" .)
serve() { "$@" > /dev/null 2>&1 & pids+=($!); sleep 0.5; }

# verdict STATUS TEXT SCENARIO SEED PORT: drive, then judge the saved trace again.
verdict() {
  local status=$1 text=$2 scenario=$3 seed=$4 port=$5 got=0 again=0
  bin/vigil drive models/workload.vigil --scenario "$scenario" --seed "$seed" --port "$port" --out "$work/trace" > "$work/out" 2>&1 || got=$?
  if [[ $got != "$status" ]] || ! grep -qF -- "$text" "$work/out"; then
    echo "FAIL: scenario $scenario seed $seed port $port (exit $got, wanted $status and: $text)"; cat "$work/out"; exit 1
  fi
  bin/vigil judge models/workload.vigil "$work/trace" --unit ns > /dev/null 2>&1 || again=$?
  [[ $again == "$status" ]] || { echo "FAIL: the saved trace judged differently ($again, not $status)"; exit 1; }
  echo "ok   port $port, scenario $scenario, seed $seed: $text"
}

serve "$work/gosrv" 18181
serve "$work/gosrv" 18182 150       # every handler takes 150 ms
serve "$work/gosrv" 18183 0 100     # idle connections close after 100 ms

for seed in 0 1 2; do verdict 0 "every property holds" 1 $seed 18181; done
verdict 0 'replies tallied "200": 586' 1 0 18181
verdict 1 "✗ answered: 586 times" 1 0 18182
verdict 1 "✗ every_request_answered" 3 0 18183
verdict 1 "requests met a closed connection" 3 0 18183
verdict 0 "every property holds" 3 0 18181

if [[ -n ${WIRELAB_C_SERVER:-} ]]; then
  serve "$WIRELAB_C_SERVER" 18180
  for seed in 0 1 2; do verdict 0 "every property holds" 1 $seed 18180; done
  verdict 0 'replies tallied "200": 586' 1 0 18180
fi

got=0
bin/vigil drive models/workload.vigil --port 18199 > "$work/out" 2>&1 || got=$?
[[ $got == 2 ]] && grep -qF "is a server listening there" "$work/out" || { echo "FAIL: a missing server"; exit 1; }
echo "ok   a missing server is reported"
