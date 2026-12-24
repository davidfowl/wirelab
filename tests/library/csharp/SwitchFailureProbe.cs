using Http11;

// Report transport events only. The portable runner computes the expected
// request prefix and the point where the protocol can take ownership.
sealed class SwitchFailureProbe(byte[] input, int width, int cut) : TestConnection(input)
{
    readonly IOException writeError = new("write failed");
    readonly IOException readError = new("read failed");
    readonly IOException closeError = new("cleanup failed");
    int fetched, closes;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
    {
        while (!data.IsEmpty)
        {
            int size = Math.Min(Math.Min(width, data.Length), cut - output.WrittenCount);
            if (size == 0) throw writeError;
            await base.WriteAsync(data[..size], token);
            data = data[size..];
        }
    }

    public override ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
    {
        int n = Read(data.Span[..Math.Min(width, data.Length)]);
        if (n == 0) throw readError;
        fetched += n;
        return new(n);
    }

    public override ValueTask DisposeAsync()
    {
        closes++;
        return ValueTask.FromException(closeError);
    }

    async Task Observe(string op)
    {
        await using var client = new ClientConnection(this, "origin.test:443");
        ClientHandoff owner = null;
        string outcome;
        try
        {
            owner = op switch
            {
                "connect" => await client.OpenTunnelAsync(),
                "upgrade" => await client.UpgradeAsync("/chat", "chat/Ab"),
                _ => throw new ArgumentException(op)
            };
            outcome = "switched";
        }
        catch (IOException ex) when (ex == writeError) { outcome = "write"; }
        catch (IOException ex) when (ex == readError) { outcome = "read"; }
        catch (InvalidDataException) { outcome = "refused"; }

        int before = closes;
        if (client.CanSend || client.RetirementError != (owner == null ? closeError : null))
            throw new Exception("Incorrect HTTP retirement");
        await client.DisposeAsync();
        if (owner != null)
        {
            if (closes != 0) throw new Exception("Lost protocol stream");
            try { await owner.DisposeAsync(); throw new Exception("Lost close failure"); }
            catch (IOException ex) when (ex == closeError) { }
        }
        string sent = output.WrittenCount == 0 ? "-" : Convert.ToHexStringLower(output.WrittenSpan);
        Console.WriteLine($"{outcome} {fetched} {before} {closes} {sent}");
    }

    public static async Task Run()
    {
        while (Console.ReadLine() is string line)
        {
            var parts = line.Split(' ');
            int cut = parts[2] == "-" ? int.MaxValue : int.Parse(parts[2]);
            var probe = new SwitchFailureProbe(parts[3] == "-" ? [] : Convert.FromHexString(parts[3]),
                int.Parse(parts[1]), cut);
            await probe.Observe(parts[0]);
        }
    }
}
