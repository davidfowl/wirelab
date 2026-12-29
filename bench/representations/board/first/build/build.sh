#!/usr/bin/env bash
# Publish from a pinned example. Retain the checked compiler inputs beside the native executable.
set -euo pipefail
umask 077
out=$(realpath "${1:?output directory}")
arm=${2:?stock, indexed or lazy}
kind=${3:?ordinary or probe}
case "$arm" in stock|indexed|lazy) ;; *) exit 2 ;; esac
case "$kind" in ordinary|probe) ;; *) exit 2 ;; esac
here=bench/representations/board/first/build
app=examples/apps/csharp
pin=4884ec8d7ea6aa1abee43e13a3ea419abcecc18f
dir=$out/$arm-$kind
tree=$(mktemp -d "$out/export.XXXXXXXX")
trap 'rm -rf -- "$tree"' EXIT
mkdir "$dir"
git archive "$pin" Directory.Build.props global.json src/csharp "$app" | tar -xC "$tree"
if [[ $arm != stock ]]; then
    (cd "$tree" && git apply -) < "$here/indexed.patch"
fi
if [[ $arm == lazy ]]; then
    (cd "$tree" && git apply -) < "$here/lazy.patch"
fi
host="$tree/$app/Program.cs"
sed -i '/^    MaxBodyBytes/i\    MaxConnections = int.Parse(args[1]),' "$host"
if [[ $kind == probe ]]; then
    sed -i 's/^await HttpServer.ListenAsync/var listening = HttpServer.ListenAsync/' "$host"
    cat >> "$host" <<'CS'
while (Console.ReadLine() is { } command)
{
    if (command == "collect")
    {
        GC.Collect(2, GCCollectionMode.Aggressive, blocking: true, compacting: true);
        GC.WaitForPendingFinalizers();
        GC.Collect(2, GCCollectionMode.Aggressive, blocking: true, compacting: true);
    }
    else if (command != "sample") throw new InvalidDataException();
    long allocated = GC.GetTotalAllocatedBytes(true);
    long used = GC.GetTotalMemory(false);
    var last = GC.GetGCMemoryInfo();
    Console.WriteLine($"{allocated} {used} {last.TotalCommittedBytes} {GC.CollectionCount(0)} {GC.CollectionCount(1)} {GC.CollectionCount(2)} {Environment.ProcessorCount} {System.Runtime.GCSettings.IsServerGC}");
}
await listening;
CS
fi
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
cp "$lib" "$obj/Apps.dll" "$dir"
mkdir "$dir/app"
cp "$tree/publish/Apps" "$dir/app/"
sha256sum "$dir/"*.dll "$dir/app/Apps"
