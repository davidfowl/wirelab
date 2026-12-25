# C# handler

```sh
dotnet run --project examples/csharp -c Release -- 8080
```

[Example.csproj](Example.csproj) references the [.NET 11 library](../../src/csharp/Http11). [Program.cs](Program.cs) returns a ValueTask for each request. Use the supplied cancellation token when awaiting application I/O. The listener can call the handler concurrently.

The optional second argument caps connections per client address. For example,
`dotnet run --project examples/csharp -c Release -- 8080 4` accepts up to four
connections per IPv4 address or IPv6 /64. Omit it or pass zero to disable the
limit. A reverse proxy can make many clients share the same address.
