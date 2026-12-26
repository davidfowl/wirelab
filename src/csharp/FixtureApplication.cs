using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Http11;

// One instance per request. None of the test resources, validators or
// protocol-switch destinations are compiled into Http11.dll.
internal sealed partial class FixtureApplication : ServerApplication
{
    static readonly byte[] Health = "ok\n"u8.ToArray();
    Tags required, excluded;
    Ranges ranges;
    DateField ius, ims;
    bool localTrace, tagged;
    int resource, routing, selected;
    HandlerApplication? handler;
    bool earlyFinal, drain;

    public override string TunnelAuthority => FixtureOptions.TunnelAuthority;
    public override string UpgradeProtocol => FixtureOptions.Protocol;

    public override void ObserveHeader(string name, string value)
    {
        switch (name)
        {
            case "range": ranges.Push(value); break;
            case "if-range": ranges.IfRange(value); break;
            case "if-unmodified-since": ius.Push(value); break;
            case "if-modified-since": ims.Push(value); break;
            // RFC 9110 §13.1. If-Match requires strong comparison.
            case "if-match": required.Push(value, true); break;
            case "if-none-match": excluded.Push(value, false); break;
            case "connection": localTrace |= NominatesTrace(value); break;
        }
    }

    static bool NominatesTrace(ReadOnlySpan<char> value)
    {
        foreach (var range in value.Split(','))
            if (value[range].Trim(" \t").Equals("x-trace", StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    public override (BodyHandling Handling, bool SendContinue) Prepare(in RequestHead head)
    {
        string path = head.Path;
        if (head.Method == "CONNECT" || head.Method == "GET" && path == FixtureOptions.HandoffPath)
        {
            // The fixture requires a switch on this path. Refuse an ineligible
            // offer before 100 Continue, just as the original vectors require.
            if (head.Method != "CONNECT" && head.UpgradeProtocol == null) throw new InvalidDataException();
            handler = Switch;
            return (BodyHandling.Buffer, head.Continue);
        }

        resource = Resource(path);
        routing = path == "*" ? 0 : MethodTable.Step(resource, Verb(head.Method));
        tagged = path is FixtureOptions.HealthPath or "/status/304";
        if (routing == 0 && resource is 1 or 2)
            routing = Condition(required, excluded, tagged || path == "/authority", tagged, resource == 2, ius.Stamp, ims.Stamp);
        selected = routing == 0 && tagged && head.Method == "GET" ? ranges.Select(Health.Length) : 200;
        if (selected == 416) routing = 416;
        if (routing is 304 or >= 400 && head.Continue)
        {
            // RFC 9110 §10.1.1. Send the final status without granting or
            // consuming an upload. Unread bytes rule out reuse (RFC 9112 §9.3).
            earlyFinal = true;
            return (BodyHandling.Pull, false);
        }
        if (routing == 0 && head.Method == "POST")
        {
            if (path is FixtureOptions.EchoPath or FixtureOptions.TrailerPath) return (BodyHandling.Buffer, head.Continue);
            if (path == "/stream") handler = Duplex;
        }
        drain = handler == null;
        return (BodyHandling.Pull, head.Continue);
    }

    public override async Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime)
    {
        if (handler != null) return await handler.RespondAsync(wire, head, [], body, trailers, lifetime);
        if (earlyFinal || drain)
        {
            if (!await wire.FinishFixtureBodyAsync(drain, lifetime)) return false;
            if (earlyFinal) head = head with { Close = true };
        }
        if (routing != 0)
            await MethodReply(wire, routing, resource, head.Close, tagged);
        else if (head.Method == "POST" && head.Path == FixtureOptions.TrailerPath)
            await TraceReply(wire, body, trailers, head.Te && head.Willing && !localTrace, head.Close);
        else
            await ReplyAsync(wire, head, body);
        return !head.Close;
    }

    async Task ReplyAsync(Wire wire, RequestHead head, BodyBuffer? body)
    {
        int status = 200;
        ReadOnlyMemory<byte> data = default;
        switch (head.Method, head.Path)
        {
            case ("OPTIONS", "*"): status = 204; break;
            case ("GET" or "HEAD", FixtureOptions.HealthPath or "/status/304"): data = Health; break;
            case ("GET" or "HEAD", "/authority"): data = Encoding.UTF8.GetBytes(head.Authority); break;
            case ("GET" or "HEAD", "/status/204"): status = 204; break;
            case ("GET" or "HEAD", "/status/205"): status = 205; break;
            case ("POST", FixtureOptions.EchoPath):
                if (body != null) data = body.Written;
                break;
            default: status = 404; break;
        }
        string extra = tagged ? Validator + AcceptBytes + LastModified : "";
        if (selected == 206)
        {
            status = 206;
            extra = Validator + AcceptBytes + (ranges.Guard is null ? LastModified : "") +
                $"Content-Range: bytes {ranges.Begin}-{ranges.End - 1}/{data.Length}\r\n";
            data = data[ranges.Begin..ranges.End];
        }
        string framing = status is 204 or 304 ? "" : $"Content-Length: {data.Length}\r\n";
        if (head.Path == "*") framing = "Allow: GET, HEAD, POST, OPTIONS\r\n";
        await wire.Write(Wire.Start(status, head.Close) + extra + framing + "\r\n");
        if (head.Method != "HEAD") await wire.WriteBytes(data);
    }
}
