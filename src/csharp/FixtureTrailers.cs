using Http11;
using System.Threading.Tasks;

sealed partial class FixtureApplication
{
    static readonly byte[] EmptyTrailers = "\r\n"u8.ToArray();

    static async Task TraceReply(Wire wire, BodyBuffer? body, HttpField[] fields, bool negotiated, bool close)
    {
        var block = negotiated ? Wire.TrailerBlock(fields, true) : EmptyTrailers;
        await wire.Write(Wire.Start(200, close) + "Transfer-Encoding: chunked\r\n" +
                         (block.Length > 2 ? "Trailer: X-Trace\r\n" : "") + "\r\n");
        if (body != null) await wire.WriteChunkAsync(body.Written);
        await wire.EndTrailersAsync(block);
    }
}
