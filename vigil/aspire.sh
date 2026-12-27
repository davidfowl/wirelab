#!/usr/bin/env bash
# Shows one run of a scenario in a trace viewer that takes OTLP over HTTP,
# such as the Aspire dashboard:
#
#   docker run -d -p 18888:18888 -p 4318:18890 \
#       -e ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS=true \
#       mcr.microsoft.com/dotnet/aspire-dashboard:latest
#   ./aspire.sh models/os.vigil 2          # FILE [SCENARIO [SEED]]
#   open http://localhost:18888/traces
#
# vigil itself only writes two files. This script sends them, and places the
# run a minute ago so that "the last five minutes" of a metrics chart shows it.
# OTLP_ENDPOINT (default http://localhost:4318) says where.
set -euo pipefail
cd "$(dirname "$0")"
file=$1 scenario=${2:-1} seed=${3:-0}
endpoint=${OTLP_ENDPOINT:-http://localhost:4318}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bin/vigil observe "$file" --scenario "$scenario" --seed "$seed" --epoch $(($(date +%s) - 60)) \
  --otlp "$work/traces.json" --otlp-metrics "$work/metrics.json" || true
for kind in traces metrics; do
  curl -fsS -o /dev/null -X POST "$endpoint/v1/$kind" -H 'Content-Type: application/json' --data-binary "@$work/$kind.json"
  echo "sent $kind to $endpoint/v1/$kind"
done
