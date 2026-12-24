# C# handler

```sh
dotnet run --project examples/csharp -c Release -- 8080
```

[Example.csproj](Example.csproj) references the [.NET 11 library](../../src/csharp/Http11). [Program.cs](Program.cs) returns a ValueTask for each request. Use the supplied cancellation token when awaiting application I/O. The listener can call the handler concurrently.
