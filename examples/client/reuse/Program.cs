using System.Net.Sockets;

if (args.Length != 1 || !ushort.TryParse(args[0], out var port) || port == 0) return 2;

await using var session = new GetSession(port);
try
{
    while (Console.ReadLine() is { } path)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var response = await session.GetAsync(path, deadline.Token);
        Console.WriteLine($"{session.Connections} {session.IdleEnds} {response.StatusCode} {Convert.ToBase64String(response.Body.Span)}");
    }
    return 0;
}
catch (Exception error) when (error is IOException or SocketException or OperationCanceledException
                              or InvalidDataException or ArgumentException)
{
    Console.Error.WriteLine(error.GetType().Name);
    return 1;
}
