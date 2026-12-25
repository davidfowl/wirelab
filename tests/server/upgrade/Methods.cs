using System.Text;
using Http11;

internal static class Methods
{
    sealed class Peer(string input) : TestConnection(Encoding.ASCII.GetBytes(input))
    {
        public string Output => Encoding.ASCII.GetString(output.WrittenSpan);
    }

    static async Task Offer(ServerOptions options, string method, bool eligible,
        string fields = "", string data = "", string target = "/")
    {
        using var peer = new Peer($"{method} {target} HTTP/1.1\r\nHost: test\r\nConnection: Upgrade\r\n" +
            "Upgrade: chat\r\n" + fields + "\r\n" + data);
        int calls = 0, owners = 0;
        await HttpServer.ServeConnectionAsync(peer, options, (request, _) =>
        {
            calls++;
            if (request.Method != method || request.UpgradeProtocol != (eligible ? "chat" : null))
                throw new InvalidDataException("Wrong offer");
            return ValueTask.FromResult(eligible ? HttpResponse.AcceptUpgrade((_, _) =>
            {
                owners++;
                return ValueTask.CompletedTask;
            }) : new HttpResponse(403));
        });
        string start = eligible ? "HTTP/1.1 101 " : "HTTP/1.1 403 ";
        if (calls != 1 || owners != (eligible ? 1 : 0) || !peer.Output.StartsWith(start, StringComparison.Ordinal))
            throw new InvalidDataException($"Unexpected outcome for {method}: {peer.Output}");
    }

    public static async Task Check()
    {
        var defaults = new ServerOptions { UpgradeProtocol = "chat" };
        var methods = defaults with { UpgradeMethods = ["POST", "HEAD", "OPTIONS", "Custom"] };
        var uploads = methods with { AllowUpgradeWithBody = true };
        const string length = "Content-Length: 1\r\n";
        const string chunked = "Transfer-Encoding: chunked\r\n";
        const string emptyChunks = "0\r\n\r\n";
        await Offer(defaults, "GET", true);
        await Offer(defaults, "GET", true, "Content-Length: 0\r\n");
        await Offer(defaults, "GET", false, chunked, emptyChunks);
        await Offer(uploads, "POST", true, chunked, emptyChunks);
        await Offer(defaults, "GET", false, length, "a");
        await Offer(defaults, "POST", false);
        await Offer(defaults with { AllowUpgradeWithBody = true }, "POST", false, length, "a");
        await Offer(methods, "GET", false);
        await Offer(methods, "POST", true);
        await Offer(methods, "HEAD", true);
        await Offer(methods, "OPTIONS", true, target: "*");
        await Offer(methods, "Custom", true);
        await Offer(methods, "custom", false);
        await Offer(methods, "POST", false, length, "a");
        await Offer(uploads, "POST", true, length, "a");
        await Offer(uploads, "POST", false, "Connection: close\r\n" + length, "a");
        await Offer(uploads with { MaxRequests = 1 }, "POST", false, length, "a");
        // No body means no 100 grant. RFC 9110 §7.8 rules out sending 101 first.
        await Offer(uploads, "POST", false, "Expect: 100-continue\r\nContent-Length: 0\r\n");

        foreach (var invalid in new ServerOptions[] {
            defaults with { UpgradeMethods = default }, defaults with { UpgradeMethods = [] },
            defaults with { UpgradeMethods = [""] }, defaults with { UpgradeMethods = [null!] },
            defaults with { UpgradeMethods = ["GET", "CONNECT"] }, defaults with { UpgradeMethods = ["a b"] },
            defaults with { UpgradeMethods = ["é"] }, defaults with { UpgradeMethods = [new string('a', 8192)] }
        })
        {
            try { await Offer(invalid, "GET", false); }
            catch (ArgumentException e) when (e.ParamName == nameof(ServerOptions.UpgradeMethods)) { continue; }
            throw new InvalidDataException("Invalid Upgrade method accepted");
        }
        Console.WriteLine("Upgrade passed 18 method and policy cases and 8 invalid settings");
    }
}
