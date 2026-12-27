#!/bin/sh
# Link the public archive and require all server profiles, including both
# out-of-band probes. A missing adapter must fail the gate.
set -eu
cd "$(dirname "$0")/../.."
src/c/build.sh fixtures
set -- python3 conformance/suite.py conformance/c17.json --servers-only C17
if [ "${WL_SHARED_LOOPBACK:-0}" = 1 ]; then
    exec "$@"
fi
exec python3 tools/netns.py "$@"
