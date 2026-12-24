using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;

if (args is ["serve"])
{
    await Wire.Listen(FixtureOptions.Server, static () => new FixtureApplication(), default);
    return 0;
}

if (args is ["policy" or "cil"] || args.Length == 1 && args[0].EndsWith("-cil", StringComparison.Ordinal))
{
    return Diagnostics.Run(args);
}

try
{
    if (args is ["request", ..]) return await Wire.RequestOnce(args);
    if (args is ["handoff", var kind, var target])
    {
        await Wire.Handoff(kind, target);
        return 0;
    }
    if (args is ["download"] or ["exchange", _, ..] or ["pipeline" or "pipeline-fields" or "pipeline-sections", _, ..])
    {
        bool live = args[0] == "download";
        var fields = args[0] switch
        {
            "pipeline-fields" => Wire.FieldOutput.Headers,
            "pipeline-sections" => Wire.FieldOutput.Both,
            _ => Wire.FieldOutput.None
        };
        await Wire.Exchange(live ? ["GET"] : args[1..], live, args[0].StartsWith("pipeline", StringComparison.Ordinal),
            Console.OpenStandardOutput(), fields);
        return 0;
    }
    bool range = args is ["range", _, _, _];
    if (!range && args is not ["upload" or "trailers", _]) return 2;
    string portText = args[1];
    if (portText is not ("18090" or "18091" or "18092" or "18093" or "18094" or "18095"))
        return 2;
    using var timeout = new CancellationTokenSource(FixtureOptions.ExchangeTimeout);
    using var socket = new TcpClient { NoDelay = true };
    await socket.ConnectAsync(IPAddress.Loopback, int.Parse(portText), timeout.Token);
    using var wire = new Wire(socket.GetStream(), timeout.Token);
    if (range) await wire.GetRange(portText, args[2], args[3], Console.OpenStandardOutput());
    else await wire.Upload(portText, args[0] == "trailers", Console.OpenStandardInput(), Console.OpenStandardOutput());
    return 0;
}
catch (Exception ex) when (ex is Wire.Rejection or SocketException or IOException or InvalidDataException or OperationCanceledException)
{
    Console.Error.WriteLine(ex.Message);
    return 1;
}
