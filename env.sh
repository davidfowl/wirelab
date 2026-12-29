# Tools and scratch space live beside the checkout. See scripts/setup-toolchains.sh.
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [[ -f "$root/activate.sh" ]]; then source "$root/activate.sh"; fi
export RUSTUP_HOME="$root/.tools/rustup" CARGO_HOME="$root/.tools/cargo"
export PATH="$root/.tools/lean/bin:$root/.tools/dotnet11:$root/.tools/dafny:$CARGO_HOME/bin:$PATH"
export DOTNET_ROOT="$root/.tools/dotnet11"
export DOTNET_GENERATE_ASPNET_CERTIFICATE=false DOTNET_CLI_USE_MSBUILD_SERVER=0
export DOTNET_CLI_HOME=$root/scratch DOTNET_CLI_TELEMETRY_OPTOUT=1
export DAFNY_HOME="$root/.tools/dafny"
export XDG_CACHE_HOME="$root/scratch/cache"
export PATH="$root/.tools/bin:$PATH"
export BAZELISK_HOME="$XDG_CACHE_HOME/bazelisk"
export PATH="$root/.tools/go1275/go/bin:$PATH" GOCACHE="$root/scratch/go-cache"
# Only where Clang 19 is installed, as setup-toolchains.sh and CI do on Linux.
if type -P clang-19 ld.lld-19 >/dev/null; then
  BLOOD_CC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/native/clang-19"
  export BLOOD_CC BLOOD_LD=lld
fi
