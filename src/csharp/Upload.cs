using Http11;
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire
{
    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    async Task SendBody(Stream source, byte[] buf, int n, bool trace)
    {
        int left = Limit;
        while (true)
        {
            if (n > left) throw new InvalidDataException("Body too large");
            if (n == 0)
            {
                await EndChunksAsync(trace);
                return;
            }
            left -= n;
            await WriteChunkAsync(buf.AsMemory(0, n));
            // Console input may block its calling thread. Keep the response
            // reader independent even if the producer does not close stdin.
            n = await Task.Run(() => source.Read(buf, 0, buf.Length), token).WaitAsync(token);
        }
    }

    // A failed producer cannot emit the last chunk. A peer waiting for
    // that delimiter may never send a response, even after sending 100.
    async Task<T> WhileSending<T>(Task<T> read, Task? writer)
    {
        if (writer != null && !writer.IsCompletedSuccessfully &&
            await Task.WhenAny(read, writer) == writer && !writer.IsCompletedSuccessfully)
        {
            // This one-shot connection cannot be reused. Unblock the read
            // and observe its completion before propagating the writer error.
            transport.Dispose();
            try { await read; }
            catch (Exception ex) when (ex is IOException or ObjectDisposedException or
                                       OperationCanceledException or InvalidDataException or SocketException)
            { }
            await writer;
        }
        return await read;
    }

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    public async Task Upload(string port, bool trace, Stream source, Stream output)
    {
        Task? writer = null;
        var buf = new byte[Http11.Limits.ReadBufferBytes];
        int first = await source.ReadAsync(buf, token);
        bool sent = first == 0;
        string framing = sent ? "Content-Length: 0" : "Expect: 100-continue\r\nTransfer-Encoding: chunked";
        if (trace)
        {
            if (sent) framing = "Transfer-Encoding: chunked";
            await Write($"POST {FixtureOptions.TrailerPath} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{framing}\r\nTrailer: X-Trace\r\nTE: trailers\r\nConnection: TE, close\r\n\r\n");
            if (sent) await SendBody(source, buf, 0, true);
        }
        else await Write($"POST {FixtureOptions.EchoPath} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{framing}\r\nConnection: close\r\n\r\n");
        for (int i = 0; i <= Gate.MaximumInterim; i++)
        {
            var (status, mode, size, _) = await WhileSending(Head(false), writer);
            int action = Gate.Step(sent, status, i);
            if (action == 1)
            {
                writer = SendBody(source, buf, first, trace);
                sent = true;
            }
            if (action != 2) continue;
            if (status != 200 || !sent) throw new InvalidDataException("Upload refused");
            using var stage = new BodyBuffer();
            var trailers = await WhileSending(Pump(mode, size, stage), writer);
            if (writer != null) await writer;
            if (trace) await WriteSummaryAsync(output, token, stage.Length);
            await output.WriteAsync(stage.Written, token);
            if (trace) await output.WriteAsync(TrailerBlock(trailers, false), token);
            return;
        }
        throw new InvalidDataException("Too many interim responses");
    }

    internal static byte[] TrailerBlock(HttpField[] fields,bool traceOnly) {
        var text=new StringBuilder();
        foreach (var t in fields) {
            if (!traceOnly || t.Name=="x-trace") text.Append(t.Name).Append(':').Append(t.Value).Append("\r\n");
        }
        return Encoding.Latin1.GetBytes(text.Append("\r\n").ToString());
    }
}
