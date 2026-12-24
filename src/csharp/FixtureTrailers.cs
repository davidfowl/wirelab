using System;
using System.IO;
using System.Threading.Tasks;

sealed partial class FixtureApplication
{
    async Task TraceReply(Wire wire,MemoryStream? body,Wire.Trailer[] fields,bool negotiated,bool close) {
        var block=negotiated ? Wire.TrailerBlock(fields,true) : "\r\n"u8.ToArray();
        await wire.Write(Wire.Start(200,close)+"Transfer-Encoding: chunked\r\n"+
                    (block.Length>2?"Trailer: X-Trace\r\n":"")+"\r\n");
        if (body is { Length: > 0 }) {
            await wire.Write($"{body.Length:x}\r\n");
            await wire.WriteBytes(body.GetBuffer().AsMemory(0,(int)body.Length));
            await wire.Write("\r\n");
        }
        await wire.Write("0\r\n");
        await wire.WriteBytes(block);
    }
}
