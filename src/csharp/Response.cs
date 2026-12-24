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
    List<HttpField>? responseFields;
    bool includeTrailers;

    static byte[] FieldBlock(List<HttpField> fields)
    {
        var text = new StringBuilder();
        foreach (var field in fields)
            text.Append(field.Name).Append(':').Append(field.Value).Append("\r\n");
        return Encoding.Latin1.GetBytes(text.Append("\r\n").ToString());
    }

    async Task<(int status, Mode mode, int size, bool close)> Head(bool headOnly)
    {
        responseFields?.Clear();
        string start = await Line();
        rangeValue = null; repeatedRange = false; multipartRange = false;
        int status = Status(start);
        if (status == 101) throw new InvalidDataException("Unexpected switch");
        // RFC 9110 §15.3.6 forbids content on 205. RFC 9112 §6.3 still
        // requires ordinary framing for GET. Grouping 205 with 204 passes a
        // zero-length check but leaves the last chunk unread (evidence/RESET.md).
        bool empty = headOnly || status is < 200 or 204 or 304;
        var negotiation = new Negotiation();
        int budget = 65536 - start.Length - 2;
        string? length = null;
        var chain = new TransferChain();
        for (int fields = 0; ; fields++)
        {
            var line = await Line();
            budget -= line.Length + 2;
            if (budget < 0) throw new InvalidDataException("Head too large");
            if (line.Length == 0) break;
            if (fields >= 100) throw new InvalidDataException("Too many fields");
            var (name, value) = Field(line);
            if (status >= 200) responseFields?.Add(new(name, value));
            switch (name)
            {
                case "content-type":
                    multipartRange |= value.Split(';', 2)[0].TrimEnd(' ', '\t').Equals("multipart/byteranges", StringComparison.OrdinalIgnoreCase);
                    break;
                case "content-range":
                    repeatedRange = rangeValue != null;
                    rangeValue = value;
                    break;
                case "transfer-encoding":
                    chain.Push(value);
                    break;
                case "content-length":
                    foreach (var part in value.Split(','))
                    {
                        string digits = part.Trim(' ', '\t');
                        if (digits.Length == 0) throw new InvalidDataException();
                        foreach (char c in digits) if (!char.IsAsciiDigit(c)) throw new InvalidDataException();
                        string canonical = digits.TrimStart('0');
                        if (length != null && canonical != length) throw new InvalidDataException();
                        length = canonical;
                    }
                    break;
                case "connection": negotiation.Connection(value); break;
            }
        }
        // RFC 9112 section 9.6 closes on the message containing the option.
        if (status < 200 && negotiation.Closing) throw new InvalidDataException("Interim close");
        var coding = chain.Finish();
        if (!ReplyGuard.Allows(status, length != null, coding != Transfer.Absent))
            throw new InvalidDataException("Invalid response framing fields");
        Mode mode = Policy.Select(empty ? Role.NoBody : Role.Response, coding, length == null ? Length.Absent : Length.Valid);
        if (mode == Mode.Reject || (!empty && chain.Unsupported)) throw new InvalidDataException();
        int n = mode == Mode.Fixed && length!.Length > 0 ? Count(length, 10) : 0;
        return (status, mode, n, negotiation.Closing || mode == Mode.Eof);
    }

    async Task Send(string method, int index)
    {
        if (method is not ("GET" or "HEAD")) throw new InvalidDataException();
        await Write($"{method} /{index} HTTP/1.1\r\nHost: 127.0.0.1:18093\r\n\r\n");
    }

    // RFC 9110 §15.3.6 concerns decoded content, after RFC 9112 framing.
    static bool MayPublish(int status, long size) => status != 205 || size == 0;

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
            using var stage = live ? null : new MemoryStream();
            var trailers = await Pump(mode, size, stage, live ? output : null);
            if (stage != null)
            {
                if (!MayPublish(status, stage.Length)) throw new InvalidDataException("Content on 205");
                if (responseFields != null) await output.WriteAsync(FieldBlock(responseFields), token);
                // RFC 9110 §6.5.1. Keep trailers distinct even for a shared name.
                if (includeTrailers) await output.WriteAsync(TrailerBlock(trailers, false), token);
                await output.WriteAsync(Encoding.ASCII.GetBytes($"{status} {stage.Length}\n"), token);
                await output.WriteAsync(stage.GetBuffer().AsMemory(0, (int)stage.Length), token);
            }
            return close;
        }
        throw new InvalidDataException("Too many interim responses");
    }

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
