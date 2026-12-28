# Can the echo still borrow the body?

The POST stops 32 bytes into the last field. The next read starts with
two field bytes and two CRLFs. Keeping the prefix in the 8,192-byte
receive buffer leaves **8,154 bytes** for the body. A GET follows it
immediately on the same stream.

| Body bytes | Stock echo used the input slice | Window echo used the input slice |
| ---: | --- | --- |
| 8,153 | Yes | Yes |
| 8,154 | Yes | Yes |
| 8,155 | Yes | No |

All 12 replies matched. At 8,153 bytes the window also took the first
byte of the GET on the second read. At 8,154 it had to finish the echo
before reading the GET. At 8,155 the POST itself needed another read.

[The peer](Program.cs) checks the projected field, each binary body byte,
dispatch order, both replies and the final close. Each write yields before
examining its bytes. For the separate body write, the peer compares the
memory region with the slice offered on the second read. This checks
identity for these JIT runs. It does not count allocations or predict
where TCP will split a message.

From the repository root, set `work` to the absolute output directory of
[the window build](../build.sh). Run each build in its own process.

```bash
set -e
source env.sh
d=bench/deployment/footprint/first_fill/writer/reconnect/frames/window/borrowed
for arm in stock scratch; do
  out="$work/$arm/borrowed"
  dotnet build "$d/Borrowed.csproj" -c Release --disable-build-servers -v:q \
    -p:Library="$work/$arm/jit/Http11.dll" --artifacts-path "$out" -o "$out/out"
  dotnet "$out/out/Borrowed.dll" "$arm"
done
```
