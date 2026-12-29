[Soak](../README.md)

# What do Kestrel and Go hold under the same traffic?

[`kestrel`](kestrel/Program.cs) and [`go`](go/main.go) answer the soak's six requests as
[our C# host](../csharp/Program.cs) does. Both compute the same bytes and sums, buffer an upload
whole, and hold room for it in one 32 MiB budget before they invite it. Without room they answer 503.

```sh
dotnet build bench/soak/peers/kestrel -c Release
(cd bench/soak/peers/go && go build -o soak main.go)
python3 -B -m bench.soak.hour Kestrel kestrel.csv --periods 20
```

They are not configured alike in everything:

- **Deadlines.** Go gets two seconds for a head, a whole request and a reply, as ours do. Kestrel has no
  deadline for a body or a reply. It asks for a rate, here 1 KiB per second after two seconds. It looks
  at its clock [once a second and adds a second](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/TimeoutControl.cs#L195),
  so its head deadline is set to one.
- **Memory.** Kestrel runs with our C# host's heap limit and garbage collector settings. Go has its defaults.
- **Limits.** Neither made our memory plan, so the driver judges replies, deadlines, sockets and
  growth, and only records the peak.

nginx is not here. Without a module it computes neither a sum nor a stream.
