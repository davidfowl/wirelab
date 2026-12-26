using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    List<HttpField>? responseFields;
    string? rangeValue;
    bool repeatedRange, multipartRange;

    async Task<(int status, Mode mode, int size, bool close)> Head(bool headOnly)
    {
        responseFields?.Clear();
        string start = await Line();
        rangeValue = null; repeatedRange = false; multipartRange = false;
        int status = Status(start);
        // RFC 9110 §15.2.2. An ordinary request never offered an upgrade.
        // CVE-2026-43974 motivates checking this path too (evidence/SWITCHES.md).
        if (status == 101) throw new InvalidDataException("Unexpected switch");
        // RFC 9110 §15.3.6 forbids content on 205. RFC 9112 §6.3 still
        // requires ordinary framing for GET. Grouping 205 with 204 passes a
        // zero-length check but leaves the last chunk unread (evidence/RESET.md).
        bool empty = headOnly || status is < 200 or 204 or 304;
        var negotiation = new Negotiation();
        int budget = Limits.SectionBytes - start.Length - 2;
        string? length = null;
        bool coded = false;
        var chain = new TransferChain();
        for (int fields = 0; ; fields++)
        {
            var line = await LineBytes();
            budget -= line.Length + 2;
            if (budget < 0) throw new InvalidDataException("Head too large");
            if (line.Length == 0) break;
            if (fields >= Limits.Fields) throw new InvalidDataException("Too many fields");
            var (name, value) = Field(line.Span);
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
                // Strict, as our servers are (#186). RFC 9110 §5.6.1 and RFC 9112
                // §6.3 allow a reader to skip an empty list element and to take
                // equal lengths. One value then has more than one reading.
                case "transfer-encoding":
                    if (coded) throw new InvalidDataException("Repeated Transfer-Encoding");
                    coded = true;
                    RequireCodingElements(value);
                    chain.Push(value);
                    break;
                case "content-length":
                    if (length != null || value.Length == 0) throw new InvalidDataException("Expected one Content-Length");
                    foreach (char c in value) if (!char.IsAsciiDigit(c)) throw new InvalidDataException("Expected one Content-Length");
                    length = value.TrimStart('0');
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
        int n = mode == Mode.Fixed && length!.Length > 0 ? Count(length) : 0;
        return (status, mode, n, negotiation.Closing || mode == Mode.Eof);
    }

    // RFC 9110 §15.3.6 concerns decoded content, after RFC 9112 framing.
    static bool MayPublish(int status, long size) => status != 205 || size == 0;
}
