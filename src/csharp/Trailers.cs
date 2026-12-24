using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;

sealed partial class Wire {
    readonly record struct Trailer(string Name,string Value);

    async Task<Trailer[]> ReadTrailers() {
        var pending=new List<Trailer>();
        int budget=Http11.Limits.SectionBytes;
        while (true) {
            string line=await Line();
            budget-=line.Length+2;
            if (budget<0) throw new InvalidDataException();
            if (line.Length==0) return pending.ToArray();
            var (name,value)=Field(line);
            if (pending.Count>=Http11.Limits.Fields || name is "host" or "content-length" or "transfer-encoding"
                or "range" or "if-range" or "if-match" or "if-none-match" or "if-modified-since" or "if-unmodified-since" or "connection" or "te" or "trailer" or "upgrade" or "expect"
                or "authorization" or "proxy-authorization" or "content-type" or "content-encoding")
                throw new InvalidDataException();
            pending.Add(new(name,value));
        }
    }

    static byte[] TrailerBlock(Trailer[] fields,bool traceOnly) {
        var text=new StringBuilder();
        foreach (var t in fields) {
            if (!traceOnly || t.Name=="x-trace") text.Append(t.Name).Append(':').Append(t.Value).Append("\r\n");
        }
        return Encoding.Latin1.GetBytes(text.Append("\r\n").ToString());
    }

    async Task TraceReply(MemoryStream body,Trailer[] fields,bool negotiated,bool close) {
        var block=negotiated ? TrailerBlock(fields,true) : "\r\n"u8.ToArray();
        await Write(Start(200,close)+"Transfer-Encoding: chunked\r\n"+
                    (block.Length>2?"Trailer: X-Trace\r\n":"")+"\r\n");
        if (body.Length!=0) {
            await Write($"{body.Length:x}\r\n");
            await transport.WriteAsync(body.GetBuffer().AsMemory(0,(int)body.Length),token);
            await Write("\r\n");
        }
        await Write("0\r\n");
        await transport.WriteAsync(block,token);
    }
}
