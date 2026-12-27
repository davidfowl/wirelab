#!/usr/bin/env bash
# Drives real HTTP servers with the workload model and checks each verdict.
# Needs bin/vigil, a C compiler and Go. Uses ports 18180 to 18183 on
# 127.0.0.1; run it under tools/netns.py when other checks may be listening.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true; rm -rf "$work"' EXIT

../src/c/build.sh app
(cd fixtures/gosrv && go build -o "$work/gosrv" .)

serve() { "$@" > /dev/null 2>&1 & pids+=($!); sleep 0.5; }
# expect STATUS TEXT COMMAND...: the exit status, and a line the output must contain
expect() {
  local status=$1 text=$2 got=0; shift 2
  "$@" > "$work/out" 2>&1 || got=$?
  if [[ $got != "$status" ]] || ! grep -qF -- "$text" "$work/out"; then
    echo "FAIL: $* (exit $got, wanted $status and: $text)"; cat "$work/out"; exit 1
  fi
  echo "ok   $text"
}

serve ../src/c/bin/example 18180
serve "$work/gosrv" 18181
serve "$work/gosrv" 18182 150       # every handler takes 150 ms
serve "$work/gosrv" 18183 0 100     # idle connections close after 100 ms

for seed in 0 1 2; do
  expect 0 "the server met every deadline" bin/vigil drive models/workload.vigil --seed $seed --port 18180 --out "$work/c.trace"
  expect 0 "every property holds" bin/vigil judge models/workload.vigil "$work/c.trace" --unit ns
  expect 0 "the server met every deadline" bin/vigil drive models/workload.vigil --seed $seed --port 18181
done
expect 1 "✗ answered: 586 times on the server" bin/vigil drive models/workload.vigil --seed 0 --port 18182
expect 1 "✗ every_request_answered" bin/vigil drive models/workload.vigil --scenario 3 --seed 0 --port 18183
expect 1 "requests met a closed connection" bin/vigil drive models/workload.vigil --scenario 3 --seed 0 --port 18183
expect 0 "the server met every deadline" bin/vigil drive models/workload.vigil --scenario 3 --seed 0 --port 18181
expect 2 "is a server listening there" bin/vigil drive models/workload.vigil --seed 0 --port 18199
