using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

if (args is ["authority-cil"]) {
    var method = typeof(Wire).GetMethod(nameof(Wire.SelectAuthority))!;
    var body = method.GetMethodBody()!;
    if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
        method.ReturnType != typeof(string) ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string),typeof(string) }))
        throw new InvalidDataException("Unexpected authority metadata");
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    return 0;
}
if (args is ["retry-cil"]) {
    foreach (string name in new[] { nameof(RetryWindow.IsReplay), nameof(RetryWindow.Preserve) }) {
        var method=typeof(RetryWindow).GetMethod(name)!;
        var body=method.GetMethodBody()!;
        if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count!=0 ||
            method.ReturnType!=(name==nameof(RetryWindow.IsReplay)?typeof(bool):typeof(uint)) ||
            !method.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[] {typeof(uint),typeof(uint)}))
            throw new InvalidDataException("Unexpected retry metadata");
        Console.WriteLine(name+" "+Convert.ToHexString(body.GetILAsByteArray()!));
    }
    return 0;
}
if (args is ["quota-cil"]) {
    foreach (var name in new[] { nameof(Quota.Admit), nameof(Quota.AllowReuse), nameof(Quota.Debit) }) {
        var method = typeof(Quota).GetMethod(name)!;
        var body = method.GetMethodBody()!;
        if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
            method.ReturnType != (name == nameof(Quota.Debit) ? typeof(uint) : typeof(bool)) ||
            !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(uint) }))
            throw new InvalidDataException("Unexpected quota metadata");
        Console.WriteLine(name + " " + Convert.ToHexString(body.GetILAsByteArray()!));
    }
    return 0;
}

if (args is ["cil"]) {
    var method = typeof(Policy).GetMethod(nameof(Policy.Select))!;
    var body = method.GetMethodBody()!;
    if (body.ExceptionHandlingClauses.Count != 0 || method.IsGenericMethod) throw new InvalidDataException();
    var bytes = body.GetILAsByteArray()!;
    var field = typeof(Policy).GetField("Table",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    if (method.Module != field.Module || !field.IsInitOnly || !method.IsStatic ||
        method.ReturnType != typeof(Mode) ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(Role), typeof(Transfer), typeof(Length) }))
        throw new InvalidDataException("Unexpected selector metadata");
    if (!BitConverter.IsLittleEndian) throw new PlatformNotSupportedException();
    var table = (Mode[])field.GetValue(null)!;
    Console.WriteLine(Convert.ToHexString(bytes));
    Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)));
    Console.WriteLine(string.Join(",", table.Select(x => (int)x)));
    foreach (var type in new[] {typeof(Role), typeof(Transfer), typeof(Length), typeof(Mode)})
    {
        var values = Enum.GetValues(type).Cast<object>().Select(Convert.ToInt32);
        if (Enum.GetUnderlyingType(type) != typeof(int) || !values.SequenceEqual(Enumerable.Range(0, Enum.GetNames(type).Length)))
            throw new InvalidDataException("Non-contiguous policy enum");
        Console.WriteLine(string.Join(",", Enum.GetNames(type)));
    }
    return 0;
}

if (args is ["century-cil"]) {
    var method=typeof(Century).GetMethod("Expand")!;
    var body=method.GetMethodBody()!;
    if (!method.IsStatic || method.IsGenericMethod || method.ReturnType!=typeof(int) ||
        body.ExceptionHandlingClauses.Count!=0 ||
        !method.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[]{typeof(int),typeof(long),typeof(long),typeof(int)}))
        throw new InvalidDataException("Unexpected century metadata");
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    return 0;
}
if (args is ["status-cil"]) {
    var method=typeof(StatusDigits).GetMethod("Combine")!;
    var body=method.GetMethodBody()!;
    if (!method.IsStatic || method.IsGenericMethod || method.ReturnType!=typeof(int) ||
        body.ExceptionHandlingClauses.Count!=0 ||
        !method.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[]{typeof(int),typeof(int),typeof(int)}))
        throw new InvalidDataException("Unexpected status metadata");
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    return 0;
}
Type? tableType = args switch {
    ["dategate-cil"] => typeof(DateGateTable),
    ["rangegate-cil"] => typeof(RangeGateTable),
    ["tag-cil"] => typeof(TagTable),
    ["condition-cil"] => typeof(ConditionTable),
    ["method-cil"] => typeof(MethodTable),
    ["version-cil"] => typeof(VersionTable),
    ["line-cil"] => typeof(LineTable),
    ["extclass-cil"] => typeof(ExtClassTable),
    ["extension-cil"] => typeof(ExtensionTable),
    ["upgrade-cil"] => typeof(UpgradeTable),
    ["literal-cil"] => typeof(LiteralTable),
    ["invitation-cil"] => typeof(InvitationTable),
    ["coding-cil"] => typeof(CodingTable),
    ["capability-cil"] => typeof(Capability),
    ["gate-cil"] => typeof(Gate),
    ["guard-cil"] => typeof(ReplyGuard),
    _ => null
};
if (tableType!=null) {
    bool coding=args[0] is not ("gate-cil" or "guard-cil" or "capability-cil");
    int arity=tableType==typeof(TagTable) || tableType==typeof(ExtClassTable)?1:2;
    var method = tableType.GetMethod(coding?"Step":"Lookup")!;
    var body = method.GetMethodBody()!;
    var field = tableType.GetField(coding?"Cells":"Table",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    if (method.Module != field.Module || !field.IsInitOnly || !method.IsStatic ||
        method.ReturnType != typeof(int) || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(Enumerable.Repeat(typeof(int),arity)))
        throw new InvalidDataException("Unexpected gate metadata");
    if (!BitConverter.IsLittleEndian) throw new PlatformNotSupportedException();
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)));
    Console.WriteLine(string.Join(",",(int[])field.GetValue(null)!));
    return 0;
}

if (args is ["policy"]) {
    foreach (var role in Enum.GetValues<Role>())
    foreach (var te in Enum.GetValues<Transfer>())
    foreach (var cl in Enum.GetValues<Length>())
        Console.WriteLine(Policy.Select(role,te,cl));
    return 0;
}
if (args is ["serve"]) { await Wire.Listen(); return 0; }
try {
    if (args is ["request", ..]) return await Wire.RequestOnce(args);
    if (args is ["handoff", var kind, var target]) {
        await Wire.Handoff(kind,target);
        return 0;
    }
    if (args is ["download"] or ["exchange", _, ..] or ["pipeline", _, ..]) {
        bool live=args[0]=="download";
        await Wire.Exchange(live ? ["GET"] : args[1..], live, args[0]=="pipeline", Console.OpenStandardOutput());
        return 0;
    }
    bool range=args is ["range", _, _, _];
    if (!range && args is not ["upload" or "trailers", _]) return 2;
    string portText=args[1];
    if (portText is not ("18090" or "18091" or "18092" or "18093" or "18094" or "18095"))
        return 2;
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
    using var socket = new TcpClient { NoDelay = true };
    await socket.ConnectAsync(IPAddress.Loopback, int.Parse(portText), timeout.Token);
    var wire = new Wire(socket.GetStream(), timeout.Token);
    if (range) await wire.GetRange(portText,args[2],args[3],Console.OpenStandardOutput());
    else await wire.Upload(portText, args[0]=="trailers", Console.OpenStandardInput(), Console.OpenStandardOutput());
    return 0;
} catch (Exception ex) when (ex is Wire.Rejection or SocketException or IOException or InvalidDataException or OperationCanceledException) {
    Console.Error.WriteLine(ex.Message);
    return 1;
}

sealed partial class Wire(Stream transport, CancellationToken token) {
    const int Limit = 16 * 1024 * 1024;
    readonly byte[] input = new byte[8192];
    int pos, end;

    async ValueTask Fill() {
        if (pos < end) return;
        pos = 0;
        end = await transport.ReadAsync(input, token);
        if (end == 0) throw new EndOfStreamException();
    }

    ValueTask<string> Line() => ReadLine(8192);

    async ValueTask<string> ReadLine(int cap) {
        var line = new StringBuilder();
        int afterCR=0;
        while (true) {
            await Fill();
            byte b=input[pos++];
            switch (LineTable.Step(b,afterCR)) {
                case 1 when line.Length<cap: line.Append((char)b); break;
                case 2: afterCR=1; break;
                case 3: return line.ToString();
                default: throw new InvalidDataException("Invalid HTTP line");
            }
        }
    }

    ValueTask Write(string s) => transport.WriteAsync(Encoding.ASCII.GetBytes(s), token);

    async Task SendBody(Stream source, byte[] buf, int n,bool trace) {
        int left = Limit;
        while (true) {
            if (n > left) throw new InvalidDataException("Body too large");
            if (n == 0) {
                await Write(trace?"0\r\nX-Trace: client\r\nX-Trace: done\r\n\r\n":"0\r\n\r\n");
                return;
            }
            left -= n;
            await Write($"{n:x}\r\n");
            await transport.WriteAsync(buf.AsMemory(0,n), token);
            await Write("\r\n");
            // Console input may block its calling thread. Keep the response
            // reader independent even if the producer does not close stdin.
            n = await Task.Run(()=>source.Read(buf,0,buf.Length),token).WaitAsync(token);
        }
    }

    // A failed producer cannot emit the last chunk. A peer waiting for
    // that delimiter may never send a response, even after sending 100.
    async Task<T> WhileSending<T>(Task<T> read, Task? writer) {
        if (writer != null && !writer.IsCompletedSuccessfully &&
            await Task.WhenAny(read, writer) == writer && !writer.IsCompletedSuccessfully) {
            // This one-shot connection cannot be reused. Unblock the read
            // and observe its completion before propagating the writer error.
            transport.Dispose();
            try { await read; }
            catch (Exception ex) when (ex is IOException or ObjectDisposedException or
                                       OperationCanceledException or InvalidDataException or SocketException) { }
            await writer;
        }
        return await read;
    }

    public async Task Upload(string port, bool trace, Stream source, Stream output) {
        Task? writer=null;
        var buf = new byte[8192];
        int first = await source.ReadAsync(buf, token);
        bool sent = first == 0;
        string framing = sent ? "Content-Length: 0" : "Expect: 100-continue\r\nTransfer-Encoding: chunked";
        if (trace) {
            if (sent) framing="Transfer-Encoding: chunked";
            await Write($"POST /trailers HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{framing}\r\nTrailer: X-Trace\r\nTE: trailers\r\nConnection: TE, close\r\n\r\n");
            if (sent) await SendBody(source,buf,0,true);
        } else await Write($"POST /echo HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{framing}\r\nConnection: close\r\n\r\n");
        for (int i = 0; i <= Gate.MaximumInterim; i++) {
            var (status, mode, size, _) = await WhileSending(Head(false),writer);
            int action = Gate.Step(sent,status,i);
            if (action == 1) {
                writer=SendBody(source,buf,first,trace);
                sent = true;
            }
            if (action != 2) continue;
            if (status != 200 || !sent) throw new InvalidDataException("Upload refused");
            using var stage = new MemoryStream();
            var trailers=await WhileSending(Pump(mode, size, stage),writer);
            if (writer!=null) await writer;
            if (trace) await output.WriteAsync(Encoding.ASCII.GetBytes($"{stage.Length}\n"),token);
            await output.WriteAsync(stage.GetBuffer().AsMemory(0,(int)stage.Length),token);
            if (trace) await output.WriteAsync(TrailerBlock(trailers,false),token);
            return;
        }
        throw new InvalidDataException("Too many interim responses");
    }
}
