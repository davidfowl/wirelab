using System.Globalization;
using System.Net.Sockets;
using Http11;

// port, name, optional listening descriptor. Every reply carries the name, so the client knows who served it.
// Stops on stdin EOF, then prints the result and how often a handler ran.
byte name = (byte)args[1][0];
long calls = 0;
const int MaxPosts = 1_000_000;
bool recording = args.Length == 4 && args[3] == "receipts";
if (args.Length != 2 && args.Length != 3 && !recording) throw new ArgumentException("Unexpected arguments");
var posts = recording ? new List<int>() : null;
using var stop = new CancellationTokenSource();
var options = new ServerOptions { Port = int.Parse(args[0]), MaxConnections = 64, Backlog = 1024, ShutdownTimeout = TimeSpan.FromSeconds(5) };
RequestHandler handle = async (request, token) =>
{
    await Task.CompletedTask;
    Interlocked.Increment(ref calls);
    if (posts is not null && request.Method == "POST")
    {
        // In this probe the application effect is appending the ID. A
        // successful append can precede a lost reply (RFC 9110 §9.2.2).
        ReadOnlySpan<char> target = request.Target;
        if (!target.StartsWith("/?") || !target.EndsWith("-") || target.Length < 4 || target[2] == '0'
            || !int.TryParse(target[2..^1], NumberStyles.None, CultureInfo.InvariantCulture, out int id)
            || id is < 1 or > MaxPosts || request.Body.Length != 9000
            || request.Body.Span.ContainsAnyExcept((byte)'p'))
            throw new InvalidDataException("Unexpected rollout POST");
        lock (posts)
        {
            if (posts.Count == MaxPosts) throw new InvalidDataException("Full application log");
            posts.Add(id);
        }
    }
    // A large reply is likely to be on its way when the stop arrives.
    if (request.Path == "/large")
        return HttpResponse.Stream(async (body, _) =>
        {
            for (int i = 0; i < 512; i++) await body.WriteAsync(16384, span => { span.Fill(name); return span.Length; });
        }, 512 * 16384);
    return HttpResponse.Text($"{(char)name}{request.QueryString}{request.Body.Length}");
};
using var listener = args.Length >= 3
    ? new Socket(new SafeSocketHandle((nint)int.Parse(args[2]), ownsHandle: true))
    : null;
var serving = listener is null
    ? HttpServer.ListenGracefullyAsync(options, handle, stop.Token)
    : HttpServer.ListenGracefullyAsync(listener, options, handle, stop.Token);
_ = Task.Run(() => { Console.In.ReadToEnd(); stop.Cancel(); });
var result = await serving;
Console.WriteLine($"{result} {calls}");
if (posts is not null)
{
    Console.Write($"Posts {posts.Count}");
    foreach (int id in posts) Console.Write($" {id}");
    Console.WriteLine();
}
