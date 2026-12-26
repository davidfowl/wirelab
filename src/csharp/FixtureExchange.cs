using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    // The buffered client fixture can report the ordered fields of the
    // final response. A 103 must never contribute fields to its successor.
    public enum FieldOutput { None, Headers, Both }
    bool includeTrailers;

    static byte[] FieldBlock(List<HttpField> fields)
    {
        var text = new StringBuilder();
        foreach (var field in fields)
            text.Append(field.Name).Append(':').Append(field.Value).Append("\r\n");
        return Encoding.Latin1.GetBytes(text.Append("\r\n").ToString());
    }

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    async Task Send(string method, int index)
    {
        if (method is not ("GET" or "HEAD")) throw new InvalidDataException();
        await Write($"{method} /{index} HTTP/1.1\r\nHost: 127.0.0.1:18093\r\n\r\n");
    }

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    async Task<bool> Receive(string method, bool live, Stream output)
    {
        bool close = false;
        for (int i = 0; i <= 16; i++)
        {
            var (status, mode, size, stop) = await Head(method == "HEAD");
            close |= stop;
            // A 103 leaves the same request outstanding (RFC 9112 §9.2). Retiring
            // HEAD early also preserved our old queue invariant, but made the next
            // 200 look like a GET response. See evidence/OUTSTANDING.md.
            if (status < 200) continue;
            if (live && status != 200) throw new InvalidDataException("Expected 200");
            using var stage = live ? null : new BodyBuffer();
            var trailers = await Pump(mode, size, stage, live ? output : null);
            if (stage != null)
            {
                if (!MayPublish(status, stage.Length)) throw new InvalidDataException("Content on 205");
                if (responseFields != null) await output.WriteAsync(FieldBlock(responseFields), token);
                // RFC 9110 §6.5.1. Keep trailers distinct even for a shared name.
                if (includeTrailers) await output.WriteAsync(TrailerBlock(trailers, false), token);
                await WriteSummaryAsync(output, token, stage.Length, status);
                await output.WriteAsync(stage.Written, token);
            }
            return close;
        }
        throw new InvalidDataException("Too many interim responses");
    }

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    public static async Task Exchange(string[] methods, bool live, bool pipeline, Stream output, FieldOutput fields = FieldOutput.None)
    {
        foreach (var method in methods)
            if (method is not ("GET" or "HEAD")) throw new InvalidDataException();
        bool serial = false;
        uint previousEnd = 0;
        int index = 0;
        while (index < methods.Length)
        {
            using var timeout = new CancellationTokenSource(FixtureOptions.ConnectTimeout);
            using var socket = new TcpClient { NoDelay = true };
            await socket.ConnectAsync(IPAddress.Loopback, FixtureOptions.OriginPort, timeout.Token);
            using var wire = new Wire(socket.GetStream(), timeout.Token);
            if (fields != FieldOutput.None) wire.responseFields = [];
            wire.includeTrailers = fields == FieldOutput.Both;
            int issued = index;
            while (index < methods.Length)
            {
                timeout.CancelAfter(FixtureOptions.ExchangeTimeout);
                if (issued == index)
                {
                    int count = Math.Min(methods.Length - index, pipeline && !serial ? 16 : 1);
                    for (int j = 0; j < count; j++)
                    {
                        var method = methods[issued++];
                        await wire.Send(method, issued);
                    }
                }
                // Probe without consuming. EOF after even one octet, including
                // an interim response, belongs to Receive and is terminal.
                if (pipeline)
                {
                    try { await wire.Fill(); }
                    catch (EndOfStreamException)
                    {
                        if (RetryWindow.IsReplay((uint)index, previousEnd)) throw;
                        previousEnd = RetryWindow.Preserve(previousEnd, (uint)issued);
                        serial = true;
                        break;
                    }
                }
                bool close = await wire.Receive(methods[index], live, output);
                index++;
                if (close)
                {
                    previousEnd = RetryWindow.Preserve(previousEnd, (uint)issued);
                    // An explicit close leaves the outstanding suffix unanswered.
                    // Retry safe requests on a fresh connection, one at a time.
                    serial = true;
                    break;
                }
                if (issued == index && wire.pos != wire.end) break;
            }
        }
    }
}
