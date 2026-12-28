#!/usr/bin/env bash
# Same example and compiler settings as ../build.sh, changing only Server.cs.
set -euo pipefail
umask 077
out=$(realpath "${1:?output directory}")
here=$(dirname "$0")
tree=$(mktemp -d)
trap 'rm -rf -- "$tree"' EXIT
pin=94f36137c2de2d5926f0dd1ca7884e75f82a370e
app=examples/apps/csharp
git archive "$pin" Directory.Build.props global.json src/csharp "$app" | tar -xC "$tree"
(cd "$tree" && git apply -) < "$here/small.patch"
sed -i '/^    MaxBodyBytes/i\    MaxConnections = int.Parse(args[1]),' "$tree/$app/Program.cs"
dotnet publish "$tree/$app" -c Release --disable-build-servers "-p:PathMap=$tree=/src" \
    -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
    -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true -o "$tree/publish"
obj="$tree/$app/obj/Release/net11.0/linux-x64"
lib="$tree/src/csharp/Http11/bin/Release/net11.0/Http11.dll"
rsp="$obj/native/Apps.ilc.rsp"
grep -Fxq -- "-r:$lib" "$rsp"
grep -Fxq -- '--runtimeopt:gcServer=1' "$rsp"
grep -Fxq -- '-O' "$rsp"
grep -Fq 'obj/Release/net11.0/linux-x64/Apps.dll' "$rsp"
cmp "$tree/publish/Apps" "$tree/$app/bin/Release/net11.0/linux-x64/native/Apps"
dir="$out/small-ordinary"
mkdir "$dir" "$dir/app"
cp "$lib" "$obj/Apps.dll" "$dir"
cp "$tree/publish/Apps" "$dir/app/"
ln -s Apps "$dir/app/Store"
sha256sum "$dir/"*.dll "$dir/app/Apps"
