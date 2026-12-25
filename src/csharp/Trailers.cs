using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;

sealed partial class Wire {
    internal readonly record struct Trailer(string Name,string Value);

    async Task<Trailer[]> ReadTrailers() {
        var pending=new List<Trailer>();
        int budget=Http11.Limits.SectionBytes;
        while (true) {
            var line=await LineBytes();
            budget-=line.Length+2;
            // RFC 6585 §5. A section past its size or line limit gets 431, as
            // the head does. A forbidden trailer name stays a 400 (#109).
            if (budget<0) throw new Rejection(431);
            if (line.Length==0) return pending.ToArray();
            var (name,value)=Field(line.Span);
            if (pending.Count>=Http11.Limits.Fields) throw new Rejection(431);
            if (name is "host" or "content-length" or "transfer-encoding"
                or "range" or "if-range" or "if-match" or "if-none-match" or "if-modified-since" or "if-unmodified-since" or "connection" or "te" or "trailer" or "upgrade" or "expect"
                or "authorization" or "proxy-authorization" or "content-type" or "content-encoding")
                throw new InvalidDataException();
            pending.Add(new(name,value));
        }
    }
}
