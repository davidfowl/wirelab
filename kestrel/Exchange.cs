using System.Net;
using System.Text;

internal static class Exchange {
    internal static async Task Run(string[] methods, bool download) {
        using var handler = new SocketsHttpHandler {
            AllowAutoRedirect = false, UseProxy = false, UseCookies = false,
            MaxConnectionsPerServer = 1
        };
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:18093/") };
        var output = Console.OpenStandardOutput();
        int index = 0;
        foreach (var method in methods) {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            using var request = new HttpRequestMessage(method switch {
                "HEAD" => HttpMethod.Head, "GET" => HttpMethod.Get,
                _ => throw new ArgumentException(nameof(method))
            }, $"/{++index}") {
                Version = HttpVersion.Version11,
                VersionPolicy = HttpVersionPolicy.RequestVersionExact
            };
            using var response = await client.SendAsync(request,
                HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if (response.Version != HttpVersion.Version11)
                throw new InvalidDataException("Expected HTTP/1.1");
            if (download) {
                if (response.StatusCode != HttpStatusCode.OK) throw new InvalidDataException("Expected 200");
                await using var input = await response.Content.ReadAsStreamAsync(timeout.Token);
                var buffer = new byte[8192];
                int remaining = 16 * 1024 * 1024;
                while (true) {
                    int count = await input.ReadAsync(buffer, timeout.Token);
                    if (count == 0) break;
                    remaining -= count;
                    if (remaining < 0) throw new InvalidDataException("Body exceeds limit");
                    await output.WriteAsync(buffer.AsMemory(0, count), timeout.Token);
                    await output.FlushAsync(timeout.Token);
                }
                return;
            }
            await response.Content.LoadIntoBufferAsync(16 * 1024 * 1024).WaitAsync(timeout.Token);
            byte[] body = await response.Content.ReadAsByteArrayAsync(timeout.Token);
            await output.WriteAsync(Encoding.ASCII.GetBytes($"{(int)response.StatusCode} {body.Length}\n"));
            await output.WriteAsync(body);
        }
    }
}
