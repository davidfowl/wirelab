root=/workspace
source "$root/activate.sh"
export RUSTUP_HOME="$root/.tools/rustup" CARGO_HOME="$root/.tools/cargo"
export PATH="$root/.tools/lean/bin:$root/.tools/dotnet11:$root/.tools/dafny:$CARGO_HOME/bin:$PATH"
export DOTNET_ROOT="$root/.tools/dotnet11"
export DOTNET_GENERATE_ASPNET_CERTIFICATE=false DOTNET_CLI_USE_MSBUILD_SERVER=0
export DOTNET_CLI_HOME=$root/scratch DOTNET_CLI_TELEMETRY_OPTOUT=1
export DAFNY_HOME="$root/.tools/dafny"
export XDG_CACHE_HOME=/workspace/scratch/cache
export PATH="$root/.tools/bin:$PATH"
export BAZELISK_HOME="$XDG_CACHE_HOME/bazelisk"
export PATH="$root/.tools/go1275/go/bin:$PATH" GOCACHE="$root/scratch/go-cache"
