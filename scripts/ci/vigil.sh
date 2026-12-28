#!/usr/bin/env bash
# From the repository root with blood on PATH. Vigil is kept as a repository of
# its own would be: its checks are in its folder and need nothing outside it.
# It is not a member of workspace.blood. `blood test` in a server's folder runs
# the tests of every member, and Vigil's need its folder as the working directory.
set -euo pipefail
exec vigil/check.sh
