using Http11;
using System.Net;
using System.Net.Sockets;

/// <summary>Opens connections by name with a scripted resolver, for tests/library/client_connect.py.</summary>
static class ConnectProbe
{
    public static async Task Run(bool pooled, string host, int port, int limitMs, int delayMs, string rule)
    {
        string answer = "";
        var open = ClientConnect.To(host, port, new()
        {
            AttemptDelay = TimeSpan.FromMilliseconds(delayMs),
            Resolve = rule == "system" ? null : async (name, _) =>
            {
                Console.WriteLine("asked " + name);
                if (answer == "hang") await Task.Delay(Timeout.Infinite);
                if (answer == "fail") throw new SocketException((int)SocketError.HostNotFound);
                return [.. answer.Split(',', StringSplitOptions.RemoveEmptyEntries).Select(IPAddress.Parse)];
            },
            Allow = address =>
            {
                bool yes = rule switch
                {
                    "public" => ClientConnect.IsPublic(address),
                    "only" => new IPNetwork(IPAddress.Parse("127.0.0.2"), 31).Contains(address),
                    _ => true
                };
                Console.WriteLine((yes ? "try " : "deny ") + address);
                return yes;
            }
        });
        await using var pool = new ClientPool("origin.test", open, new() { ConnectTimeout = TimeSpan.FromMilliseconds(limitMs) });
        var running = new List<Task>();
        using var input = new StreamReader(Console.OpenStandardInput());
        while (await input.ReadLineAsync() is { } line)
        {
            switch (line.Split(' '))
            {
                case ["answer", var next]: answer = next; break;
                case ["public", var address]: Console.WriteLine(ClientConnect.IsPublic(IPAddress.Parse(address)) ? "yes" : "no"); break;
                case ["begin", var path]: running.Add(Send(path, path + " ")); break;
                case ["open"] when pooled: running.Add(Send("/", "")); break;
                case ["open"]: Console.WriteLine(await Open()); break;
                default: throw new InvalidDataException(line);
            }
        }

        await Task.WhenAll(running);

        async Task Send(string path, string name)
        {
            string said;
            try { said = "connected " + System.Text.Encoding.ASCII.GetString((await pool.SendAsync(new("GET", path) { Close = true })).Body.Span); }
            catch (ClientException error) when (!error.MayHaveBeenSent) { said = Word(error.InnerException!); }
            Console.WriteLine(name + said);
        }

        async Task<string> Open()
        {
            using var limit = new CancellationTokenSource(limitMs);
            try
            {
                await using var stream = (NetworkStream)await open(limit.Token);
                return "connected " + ((IPEndPoint)stream.Socket.RemoteEndPoint!).Address;
            }
            catch (Exception error) { Console.Error.WriteLine(error); return Word(error); }
        }

        static string Word(Exception error) => error switch
        {
            OperationCanceledException or TimeoutException => "timeout",
            ClientAddressException => "none allowed",
            _ => "failed"
        };
    }
}
