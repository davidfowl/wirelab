#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(cd .. && pwd)
version=11.0.101
archive="$root/scratch/dotnet-sdk-$version-linux-x64.tar.gz"
target="$root/.tools/dotnet11"
mkdir -p "$root/scratch" "$target"
sha=295c0ef8402bc44557afca3ec502aae5cff0fd3b0311e3aa617b15b04d5346bec039012c109fc27f116ab4db2b96f3af0846d72b38dfc5fd7d1aa2c0fc2d6c06
if [[ ! -f "$archive" ]] || ! echo "$sha  $archive" | sha512sum -c --status; then
    curl --fail --location --retry 3 --silent --show-error \
      "https://builds.dotnet.microsoft.com/dotnet/Sdk/$version/dotnet-sdk-$version-linux-x64.tar.gz" -o "$archive"
fi
echo "$sha  $archive" | sha512sum -c -
tar -xzf "$archive" -C "$target"
"$target/dotnet" --list-sdks
"$target/dotnet" --list-runtimes
