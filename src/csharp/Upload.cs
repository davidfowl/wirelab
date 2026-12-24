using System;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire
{
    async Task SendBody(Stream source, byte[] buf, int n, bool trace)
    {
        int left = Limit;
        while (true)
        {
            if (n > left) throw new InvalidDataException("Body too large");
            if (n == 0)
            {
                await Write(trace ? "0\r\nX-Trace: client\r\nX-Trace: done\r\n\r\n" : "0\r\n\r\n");
                return;
            }
            left -= n;
            await Write($"{n:x}\r\n");
            await transport.WriteAsync(buf.AsMemory(0, n), token);
            await Write("\r\n");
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

    public async Task Upload(string port, bool trace, Stream source, Stream output)
    {
        Task? writer = null;
        var buf = new byte[8192];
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
            using var stage = new MemoryStream();
            var trailers = await WhileSending(Pump(mode, size, stage), writer);
            if (writer != null) await writer;
            if (trace) await output.WriteAsync(Encoding.ASCII.GetBytes($"{stage.Length}\n"), token);
            await output.WriteAsync(stage.GetBuffer().AsMemory(0, (int)stage.Length), token);
            if (trace) await output.WriteAsync(TrailerBlock(trailers, false), token);
            return;
        }
        throw new InvalidDataException("Too many interim responses");
    }

    internal static byte[] TrailerBlock(Trailer[] fields,bool traceOnly) {
        var text=new StringBuilder();
        foreach (var t in fields) {
            if (!traceOnly || t.Name=="x-trace") text.Append(t.Name).Append(':').Append(t.Value).Append("\r\n");
        }
        return Encoding.Latin1.GetBytes(text.Append("\r\n").ToString());
    }
}
