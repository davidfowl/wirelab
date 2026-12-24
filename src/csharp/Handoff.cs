using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire {
    // The buffered suffix passes to the new owner before the next read.
    internal async Task Opaque(Stream output) {
        while (true) {
            if (pos==end) {
                pos=0;
                end=await transport.ReadAsync(ReadWindow,token);
                if (end==0) return;
            }
            await output.WriteAsync(input.AsMemory(pos,end-pos),token);
            await output.FlushAsync(token);
            pos=end;
        }
    }

    async Task AcceptSwitch(bool connect) {
        for (int i=0;i<=16;i++) {
            string start=await Line();
            int status=Status(start);
            var negotiation=new Negotiation();
            bool framing=false;
            int budget=65536-start.Length-2;
            for (int fields=0;;fields++) {
                var raw=await Line();
                budget-=raw.Length+2;
                if (budget<0) throw new InvalidDataException();
                if (raw.Length==0) break;
                if (fields>=100) throw new InvalidDataException();
                var (key,value)=Field(raw);
                if (key=="connection") negotiation.Connection(value);
                if (key=="upgrade" && status==101) negotiation.Upgrade(value, FixtureOptions.Protocol);
                framing|=key is "content-length" or "transfer-encoding";
            }
            if (negotiation.Closing) throw new InvalidDataException();
            if (connect && status is >=200 and <300) return;
            if (framing) throw new InvalidDataException();
            if (!connect && status==101 && negotiation.Selected && negotiation.Nominated) return;
            if (status==101 || status>=200) throw new InvalidDataException("Switch refused");
        }
        throw new InvalidDataException("Too many interim responses");
    }

    public static async Task Handoff(string kind,string port) {
        if (kind is not ("connect" or "upgrade") || port is not ("18092" or "18093" or "18094" or "18095"))
            throw new InvalidDataException();
        bool connect=kind=="connect";
        using var timeout=new CancellationTokenSource(FixtureOptions.HandoffTimeout);
        using var socket=new TcpClient { NoDelay=true };
        await socket.ConnectAsync(IPAddress.Loopback,int.Parse(port),timeout.Token);
        using var wire=new Wire(socket.GetStream(),timeout.Token);
        await wire.Write(connect ?
            $"CONNECT localhost:{port} HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n" :
            $"GET {FixtureOptions.HandoffPath} HTTP/1.1\r\nHost: localhost:{port}\r\nConnection: Upgrade\r\nUpgrade: {FixtureOptions.Protocol}\r\n\r\n");
        await wire.AcceptSwitch(connect);
        using var input=Console.OpenStandardInput();
        using var output=Console.OpenStandardOutput();
        async Task Send() {
            await input.CopyToAsync(socket.GetStream(),timeout.Token);
            socket.Client.Shutdown(SocketShutdown.Send);
        }
        await Task.WhenAll(wire.Opaque(output),Send());
    }
}
