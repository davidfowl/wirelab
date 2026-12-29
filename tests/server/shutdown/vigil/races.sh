#!/usr/bin/env bash
# Run both stop races of each named server and judge what it recorded.
set -euo pipefail
cd "$(dirname "$0")/../../../.."
for server; do
  python -u tests/server/shutdown/vigil/race.py "../scratch/stop_race_$server.trace" "$server" 10
  vigil/bin/vigil judge spec/vigil/stop_race.vigil "../scratch/stop_race_$server.trace" --unit ns > /dev/null
  python -u tests/server/shutdown/vigil/race.py --cut "../scratch/stop_cut_$server.trace" "$server" 10
  vigil/bin/vigil judge spec/vigil/stop_cut.vigil "../scratch/stop_cut_$server.trace" --unit ns > /dev/null
done
