using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    int switchStatus;
    // With a limit, read a refusal to its end. Without one, fail at its head.
    internal long? RefusalLimit { get; init; }

    internal sealed class SwitchRefused(ClientResponse response) : Exception
    {
        internal ClientResponse Response => response;
    }

    internal void PrepareSwitch(string defaultAuthority, string target, string? protocol)
    {
        // RFC 9112 §§3.2, 3.2.3. CONNECT puts the destination in both
        // the request line and Host. A GET still uses the connection default.
        string authority = protocol is null ? target : defaultAuthority;
        if (protocol == null)
        {
            if (authority.Length > Limits.LineBytes - "CONNECT  HTTP/1.1".Length || !Host(authority, requirePort: true))
                throw new InvalidDataException("CONNECT requires a host and port");
            output.Append("CONNECT "u8);
            output.AsciiText(authority);
        }
        else
        {
            if (string.IsNullOrEmpty(target) || target.Length > Limits.LineBytes - "GET  HTTP/1.1".Length ||
                !target.StartsWith('/') || !Component(target, true))
                throw new InvalidDataException("Expected an origin-form target");
            // One offered layer. Do not permit a list, optional whitespace or an empty version.
            int slash = protocol.IndexOf('/');
            if (protocol.Length > Limits.LineBytes - "Upgrade: ".Length || slash == 0 || slash == protocol.Length - 1)
                throw new InvalidDataException("Invalid protocol");
            for (int i = 0; i < protocol.Length; i++)
                if (i != slash && !Token(protocol[i])) throw new InvalidDataException("Invalid protocol");
            output.Append("GET "u8);
            output.AsciiText(target);
        }
        output.Append(" HTTP/1.1\r\n"u8);
        output.Field("Host", authority, 0);
        if (protocol != null)
        {
            output.Append("Connection: Upgrade\r\n"u8);
            output.Field("Upgrade", protocol, 0);
        }
    }

    // The names that PrepareSwitch writes, and those that would frame a body, stay ours.
    internal void FinishSwitch(string? protocol, List<HttpField> headers)
    {
        if (headers.Count > Limits.Fields - (protocol == null ? 1 : 3)) throw new InvalidDataException("Too many fields");
        foreach (var (name, value) in headers)
        {
            if (ReservedHeaders.Contains(name) && !string.Equals(name, "date", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Reserved request field");
            output.Field(name, value, 0);
        }
        output.Append("\r\n"u8);
        if (output.Count > Limits.SectionBytes) throw new InvalidDataException("Request head too large");
    }

    internal async Task<ClientHandoff> SwitchAsync(string? protocol, ClientOptions options)
    {
        await transport.WriteAsync(output.Written, token);
        token.ThrowIfCancellationRequested();
        await transport.FlushAsync(token);
        token.ThrowIfCancellationRequested();
        responseFields = [];
        await AcceptSwitch(protocol == null, protocol, options.MaxInterim, options.AllowConnectClose);
        // The pooled HTTP buffer is cleared on disposal. Retain just the unread
        // suffix for the new owner, before that lease ends (spec/HANDOFF.md).
        var stream = new PrefixedStream(transport, input.AsSpan(pos, end - pos).ToArray());
        return new ClientHandoff(switchStatus, responseFields, stream);
    }

    async Task AcceptSwitch(bool connect, string? protocol, int remaining, bool allowConnectClose = false)
    {
        while (true)
        {
            string start = await Line();
            int status = Status(start);
            // RFC 9112 §6.3. This status cannot switch, whatever its fields say. It is
            // an ordinary reply, so the ordinary reader takes its fields and its body.
            if (RefusalLimit != null && status >= 200 && !(connect && status < 300))
            {
                clientBodyLimit = RefusalLimit;
                firstLine = start;
                var (_, mode, size, _) = await Head(false);
                throw new SwitchRefused(await CompleteClientReplyAsync(status, mode, size));
            }
            var negotiation = new Negotiation();
            bool framing = false;
            int budget = Limits.SectionBytes - start.Length - 2;
            for (int fields = 0; ; fields++)
            {
                var raw = await LineBytes();
                budget -= raw.Length + 2;
                if (budget < 0) throw new InvalidDataException("Head too large");
                if (raw.Length == 0) break;
                if (fields >= Limits.Fields) throw new InvalidDataException("Too many fields");
                var (key, value) = Field(raw.Span);
                if (status == 101 || status >= 200) responseFields?.Add(new(key, value));
                if (key == "connection") negotiation.Connection(value);
                if (key == "upgrade" && status == 101) negotiation.Upgrade(value, protocol);
                framing |= key is "content-length" or "transfer-encoding";
            }
            switchStatus = status;
            // RFC 9112 §6.3. A successful CONNECT ignores both framing fields,
            // even when both are present. No decoder may consume the tunnel.
            // RFC 9112 §§6.3, 9.6. Only a successful CONNECT can opt into
            // nginx's closing tunnel response. HTTP never resumes (spec/CONNECT.md).
            bool tunnel = connect && status is >= 200 and < 300;
            if (negotiation.Closing && !(tunnel && allowConnectClose))
                throw new InvalidDataException("Connection closing");
            if (tunnel) return;
            if (framing) throw new InvalidDataException("Unexpected framing on switch");
            // RFC 9110 §§7.8 and 15.2.2. A 200 may advertise Upgrade.
            // Require 101 and the single offered layer before transfer.
            // CVE-2024-23326 motivated the status control in evidence/SWITCHES.md.
            if (!connect && status == 101 && negotiation.Selected && negotiation.Nominated) return;
            if (status == 101 || status >= 200) throw new InvalidDataException("Switch refused");
            if (remaining-- == 0) throw new InvalidDataException("Too many interim responses");
        }
    }
}
