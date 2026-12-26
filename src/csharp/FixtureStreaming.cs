using System;
using System.Buffers;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class FixtureApplication
{
    // #269. Run the protocol switches and duplex echo through the same
    // response writers and scoped channels as applications using Http11.
    static readonly BufferedApplication Switch = new(static (request, _) =>
        ValueTask.FromResult(request.Method == "CONNECT"
            ? HttpResponse.AcceptTunnel(EchoChannel)
            : HttpResponse.AcceptUpgrade(EchoChannel)), FixtureOptions.Server);

    static readonly StreamingApplication Duplex = new(static (_, _, _) =>
        ValueTask.FromResult(HttpResponse.Duplex(EchoBody)), FixtureOptions.Server);

    static async ValueTask EchoChannel(ServerHandoff channel, CancellationToken token)
    {
        using var owner = MemoryPool<byte>.Shared.Rent(Limits.ReadBufferBytes);
        var block = owner.Memory[..Limits.ReadBufferBytes];
        while (await channel.ReadAsync(block) is > 0 and var count)
            await channel.WriteAsync(block[..count]);
    }

    static async ValueTask EchoBody(HttpRequestBody input, HttpResponseBody output, CancellationToken token)
    {
        using var owner = MemoryPool<byte>.Shared.Rent(Limits.ReadBufferBytes);
        var block = owner.Memory[..Limits.ReadBufferBytes];
        while (await input.ReadAsync(block) is > 0 and var count)
            await output.WriteAsync(block[..count]);
    }
}

sealed partial class Wire
{
    // Conditional replies and range metadata belong to the test application.
    // Complete an ignored body with the public reader before writing them.
    internal async ValueTask<bool> FinishFixtureBodyAsync(bool drain, CancellationTokenSource lifetime)
    {
        if (drain)
        {
            var input = new HttpRequestBody(this);
            try
            {
                try { await input.DrainAsync(); }
                finally { await input.EndAsync(this, lifetime); }
                CheckBodyClock();
            }
            catch (HttpRequestBody.ReadFailure failure)
            {
                token.ThrowIfCancellationRequested();
                await WriteError(failure.Status);
                return false;
            }
        }
        bodyTimer = null;
        lifetime.CancelAfter(options.WriteTimeout);
        return true;
    }
}
