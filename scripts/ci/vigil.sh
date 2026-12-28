#!/usr/bin/env bash
# From the repository root with blood on PATH. Vigil is kept as a repository of
# its own would be: vigil/check.sh needs nothing outside its folder. WireLab's
# scenarios and recorded runs are in spec/vigil and are checked with the tool
# that the first step builds. Vigil is not a member of workspace.blood: `blood
# test` in a server's folder runs the tests of every member, and Vigil's need
# its folder as the working directory.
set -euo pipefail
vigil/check.sh
spec/vigil/check.sh
