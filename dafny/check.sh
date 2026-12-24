#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../env.sh
export DOTNET_CLI_HOME="${DOTNET_CLI_HOME:-/workspace/scratch}"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DAFNY_HOME="$(dirname "$(readlink -f "$(command -v dafny)")")"
dafny translate cs --unicode-char:false Http.dfy -o Http.cs
dotnet build --configuration Release
dotnet bin/Release/net11.0/Http11.dll --test
