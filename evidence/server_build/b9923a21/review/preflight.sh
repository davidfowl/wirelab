#!/usr/bin/env bash
# Clean hosted runner only. Keep this checkout separate from the harness.
set -euo pipefail
[[ $REVISION == b9923a213f3c5b19a75e137ca252a088fd195573 ]]
source env.sh
work=/srv/wirelab-check
[[ ! -e $work ]]
sudo install -d -o "$(id -u)" -g "$(id -g)" "$work"
mkdir "$work/.tools" "$work/scratch"
ln -s "$DOTNET_ROOT" "$work/.tools/dotnet11"
git clone --local --no-hardlinks --no-checkout . "$work/repo"
(
  cd "$work/repo"
  git remote set-url origin https://github.com/davidfowl/wirelab.git
  git checkout -q --detach "$REVISION"
  [[ $(git rev-parse HEAD) == "$REVISION" && -f .gitignore ]]
  # Match the unmodified compiler paths of scripts/azure/verify.sh.
  # This rehearses just the managed builds, without source regeneration.
  env -i HOME="$HOME" PATH=/usr/bin:/bin LC_ALL=C.UTF-8 bash -euc '
    source env.sh
    [[ $(dotnet --version) == 11.0.101 ]]
    dotnet build tests/server/overload/live/csharp -c Release
    dotnet build tests/library/csharp -c Release
    dotnet build bench/soak/csharp -c Release
  '
  library=tests/library/csharp/bin/Release/net11.0/Http11.dll
  sha256sum "$library" "${library%.dll}.pdb" bench/soak/csharp/bin/Release/net11.0/Probe.dll
  cmp "$library" tests/server/overload/live/csharp/bin/Release/net11.0/Http11.dll
  cmp "$library" src/csharp/Http11/bin/Release/net11.0/Http11.dll
  cmp "$library" bench/soak/csharp/bin/Release/net11.0/Http11.dll
  git diff --exit-code --quiet HEAD
)
python3 -B -m evidence.server_build.b9923a21.review.guest "$1" \
  "$work/repo/tests/library/csharp/bin/Release/net11.0/Http11.dll"
