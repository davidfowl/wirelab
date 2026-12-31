using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Collections.Generic;

if (args is ["selector", var selectorLibrary])
{
    // Match Diagnostics.cil without using the fixture's copy of Policy.
    var image = Assembly.LoadFile(Path.GetFullPath(selectorLibrary));
    var policy = image.GetType("Policy", true)!;
    var types = new[] { "Role", "Transfer", "Length", "Mode" }.Select(name => image.GetType(name, true)!).ToArray();
    foreach (var type in types)
    {
        if (!type.IsEnum || Enum.GetUnderlyingType(type) != typeof(int) ||
            !Enum.GetValuesAsUnderlyingType(type).Cast<int>().SequenceEqual(Enumerable.Range(0, Enum.GetNames(type).Length)))
            throw new InvalidDataException("Unexpected policy enum");
    }
    var select = policy.GetMethod("Select", BindingFlags.Public | BindingFlags.Static)!;
    var table = policy.GetField("Table", BindingFlags.NonPublic | BindingFlags.Static)!;
    var il = select.GetMethodBody()!;
    var code = il.GetILAsByteArray()!;
    if (select.IsGenericMethod || il.ExceptionHandlingClauses.Count != 0 || il.LocalVariables.Count != 0 ||
        select.ReturnType != types[3] || !select.GetParameters().Select(p => p.ParameterType).SequenceEqual(types[..3]) ||
        table.Module != select.Module || !table.IsInitOnly || table.FieldType != types[3].MakeArrayType() ||
        !BitConverter.IsLittleEndian || code.Length < 5 || code[0] != OpCodes.Ldsfld.Value ||
        select.Module.ResolveField(BitConverter.ToInt32(code, 1)) != table ||
        table.GetValue(null) is not Array cells || cells.Length != 48)
        throw new InvalidDataException("Unexpected selector metadata");
    Console.WriteLine(Convert.ToHexString(code));
    Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(table.MetadataToken)));
    Console.WriteLine(string.Join(",", cells.Cast<object>().Select(Convert.ToInt32)));
    foreach (var type in types) Console.WriteLine(string.Join(",", Enum.GetNames(type)));
    return;
}

if (args is ["body-budget", var budgetLibrary])
{
    var type = Assembly.LoadFile(Path.GetFullPath(budgetLibrary)).GetType("Wire", true)!;
    var within = type.GetMethod("WithinBodyBudget", BindingFlags.Static | BindingFlags.NonPublic)!;
    var code = within.GetMethodBody()!;
    if (within.IsGenericMethod || code.ExceptionHandlingClauses.Count != 0 || code.LocalVariables.Count != 0 ||
        !within.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(long), typeof(long) }) ||
        within.ReturnType != typeof(bool))
        throw new InvalidDataException("Unexpected body deadline decision");
    Console.WriteLine(Convert.ToHexString(code.GetILAsByteArray()!));
    return;
}

if (args is ["request-close" or "server-handoff" or "handoff-ready", var serverLibrary]) {
    var (gateName, arity) = args[0] switch
    {
        "request-close" => ("CloseAfterRequest", 2),
        "handoff-ready" => ("HandoffReady", 5),
        _ => ("HandoffAllowed", 8)
    };
    var type = Assembly.LoadFile(Path.GetFullPath(serverLibrary)).GetType("Wire", true)!;
    var gate = type.GetMethod(gateName, BindingFlags.Static | BindingFlags.NonPublic)!;
    var code = gate.GetMethodBody()!;
    if (gate.IsGenericMethod || code.ExceptionHandlingClauses.Count != 0 || code.LocalVariables.Count != 0 ||
        !gate.GetParameters().Select(p => p.ParameterType).SequenceEqual(Enumerable.Repeat(typeof(bool), arity)) ||
        gate.ReturnType != typeof(bool))
        throw new InvalidDataException("Unexpected server decision");
    Console.WriteLine(Convert.ToHexString(code.GetILAsByteArray()!));
    return;
}

if (args is ["upgrade-table", var library]) {
    var type = Assembly.LoadFile(Path.GetFullPath(library)).GetType("UpgradeTable", true)!;
    var stepMethod = type.GetMethod("Step", BindingFlags.Static | BindingFlags.Public)!;
    var table = type.GetField("Cells", BindingFlags.Static | BindingFlags.NonPublic)!;
    var stepBody = stepMethod.GetMethodBody()!;
    if (stepMethod.IsGenericMethod || stepBody.ExceptionHandlingClauses.Count != 0 ||
        stepBody.LocalVariables.Count != 0 || !BitConverter.IsLittleEndian ||
        !stepMethod.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(int), typeof(int)}) ||
        stepMethod.ReturnType != typeof(int) || !table.IsInitOnly || table.FieldType != typeof(int[]) ||
        table.GetValue(null) is not int[] cells || cells.Length != 8 || cells.Any(cell => cell is < 0 or > 3))
        throw new InvalidDataException("Unexpected Upgrade selector");
    Console.WriteLine(JsonSerializer.Serialize(new {
        code = Convert.ToHexString(stepBody.GetILAsByteArray()!),
        token = Convert.ToHexString(BitConverter.GetBytes(table.MetadataToken)), cells
    }));
    return;
}

if (args is ["buffered-line", var bufferedLibrary]) {
    BufferedLine.Inspect(bufferedLibrary);
    return;
}

if (args is ["field", var fieldLibrary]) {
    var type = Assembly.LoadFile(Path.GetFullPath(fieldLibrary)).GetType("Wire", true)!;
    var helper = type.GetMethod("FieldFits", BindingFlags.Static | BindingFlags.NonPublic)!;
    var helperBody = helper.GetMethodBody()!;
    if (helper.IsGenericMethod || helperBody.ExceptionHandlingClauses.Count != 0 || helperBody.LocalVariables.Count != 0 ||
        !helper.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(int), typeof(int)}) ||
        helper.ReturnType != typeof(bool))
        throw new InvalidDataException("Unexpected field width method");
    Console.WriteLine(Convert.ToHexString(helperBody.GetILAsByteArray()!));
    return;
}

if (args is ["capacity", var responseLibrary]) {
    var type = Assembly.LoadFile(Path.GetFullPath(responseLibrary)).GetType("Wire", true)!;
    var capacityMethod = type.GetMethod("ResponseCapacity", BindingFlags.Static | BindingFlags.NonPublic)!;
    var capacityBody = capacityMethod.GetMethodBody()!;
    if (capacityMethod.IsGenericMethod || capacityBody.ExceptionHandlingClauses.Count != 0 || capacityBody.LocalVariables.Count != 0 ||
        !capacityMethod.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(bool), typeof(bool)}) ||
        capacityMethod.ReturnType != typeof(int))
        throw new InvalidDataException("Unexpected response capacity method");
    Console.WriteLine(Convert.ToHexString(capacityBody.GetILAsByteArray()!));
    return;
}

if (args is ["source-window", var sourceLibrary])
{
    var type = Assembly.LoadFile(Path.GetFullPath(sourceLibrary)).GetType("Wire", true)!;
    var gate = type.GetMethod("SourceWindow", BindingFlags.Static | BindingFlags.NonPublic)!;
    var code = gate.GetMethodBody()!;
    if (gate.IsGenericMethod || code.ExceptionHandlingClauses.Count != 0 || code.LocalVariables.Count != 0 ||
        !gate.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(bool), typeof(int), typeof(int)}) ||
        gate.ReturnType != typeof(int))
        throw new InvalidDataException("Unexpected source read decision");
    Console.WriteLine(Convert.ToHexString(code.GetILAsByteArray()!));
    return;
}

if (args is ["pipeline-action", var batchLibrary])
{
    var type = Assembly.LoadFile(Path.GetFullPath(batchLibrary)).GetType("Wire", true)!;
    var gate = type.GetMethod("PipelineAction", BindingFlags.Static | BindingFlags.NonPublic)!;
    var code = gate.GetMethodBody()!;
    if (gate.IsGenericMethod || code.ExceptionHandlingClauses.Count != 0 || code.LocalVariables.Count != 0 ||
        !gate.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(bool), typeof(bool), typeof(bool)}) ||
        gate.ReturnType != typeof(byte))
        throw new InvalidDataException("Unexpected pipeline decision");
    Console.WriteLine(Convert.ToHexString(code.GetILAsByteArray()!));
    return;
}

if (args is ["client-reuse", var reuseLibrary])
{
    var type = Assembly.LoadFile(Path.GetFullPath(reuseLibrary)).GetType("Wire", true)!;
    var gate = type.GetMethod("ClientReuse", BindingFlags.Static | BindingFlags.NonPublic)!;
    var code = gate.GetMethodBody()!;
    if (gate.IsGenericMethod || code.ExceptionHandlingClauses.Count != 0 || code.LocalVariables.Count != 0 ||
        !gate.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(bool), typeof(int)}) ||
        gate.ReturnType != typeof(bool))
        throw new InvalidDataException("Unexpected client reuse decision");
    Console.WriteLine(Convert.ToHexString(code.GetILAsByteArray()!));
    return;
}

if (args is ["stop-upload" or "continue-action", var clientLibrary])
{
    var type = Assembly.LoadFile(Path.GetFullPath(clientLibrary)).GetType("Wire", true)!;
    bool expect = args[0] == "continue-action";
    var decision = type.GetMethod(expect ? "OnContinueHead" : "StopUpload", BindingFlags.Static | BindingFlags.NonPublic)!;
    var uploadBody = decision.GetMethodBody()!;
    if (decision.IsGenericMethod || uploadBody.ExceptionHandlingClauses.Count != 0 || uploadBody.LocalVariables.Count != 0 ||
        !decision.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(int), expect ? typeof(int) : typeof(bool)}) ||
        decision.ReturnType != (expect ? type.GetNestedType("ContinueAction", BindingFlags.NonPublic)! : typeof(bool)))
        throw new InvalidDataException("Unexpected upload decision");
    if (expect && (Enum.GetUnderlyingType(decision.ReturnType) != typeof(int) ||
        !Enum.GetNames(decision.ReturnType).SequenceEqual(new[] {"Wait", "Send", "Deliver", "Reject"}) ||
        !Enum.GetValuesAsUnderlyingType(decision.ReturnType).Cast<int>().SequenceEqual(new[] {0, 1, 2, 3})))
        throw new InvalidDataException("Unexpected continue action encoding");
    Console.WriteLine(Convert.ToHexString(uploadBody.GetILAsByteArray()!));
    return;
}

if (args is ["stream-length" or "body-storage", var streamLibrary])
{
    bool storage = args[0] == "body-storage";
    var type = Assembly.LoadFile(Path.GetFullPath(streamLibrary))
        .GetType(storage ? "BodyBuffer" : "Http11.HttpResponseBody", true)!;
    var decision = type.GetMethod(storage ? "CanMaterialize" : "Debit", BindingFlags.Static | BindingFlags.NonPublic)!;
    var decisionBody = decision.GetMethodBody()!;
    if (decision.IsGenericMethod || decisionBody.ExceptionHandlingClauses.Count != 0 || decisionBody.LocalVariables.Count != 0 ||
        !decision.GetParameters().Select(p => p.ParameterType).SequenceEqual(
            storage ? new[] {typeof(int), typeof(int)} : [typeof(long), typeof(long)]) ||
        decision.ReturnType != (storage ? typeof(bool) : typeof(long)))
        throw new InvalidDataException("Unexpected buffer decision method");
    Console.WriteLine(Convert.ToHexString(decisionBody.GetILAsByteArray()!));
    return;
}

if (args is ["outbound" or "trailers" or "body-write", var libraryPath]) {
    var type = Assembly.LoadFile(Path.GetFullPath(libraryPath)).GetType("Wire", true)!;
    var plan = type.GetMethod("PlanResponse", BindingFlags.Static | BindingFlags.NonPublic)!;
    var planBody = plan.GetMethodBody()!;
    if (plan.IsGenericMethod || planBody.ExceptionHandlingClauses.Count != 0 || planBody.LocalVariables.Count != 0 ||
        !plan.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(int), typeof(long), typeof(bool)}) ||
        plan.ReturnType != type.GetNestedType("BodyPlan", BindingFlags.NonPublic) ||
        Enum.GetUnderlyingType(plan.ReturnType) != typeof(byte) ||
        !Enum.GetNames(plan.ReturnType).SequenceEqual(new[] {"Reject", "NoLength", "LengthOnly", "Content"}) ||
        !Enum.GetValues(plan.ReturnType).Cast<object>().Select(Convert.ToInt32).SequenceEqual(new[] {0, 1, 2, 3}))
        throw new InvalidDataException("Unexpected response plan signature or enum");
    if (args[0] == "body-write")
    {
        var select = type.GetMethod("SelectWrite", BindingFlags.Static | BindingFlags.NonPublic)!;
        var selectBody = select.GetMethodBody()!;
        if (select.IsGenericMethod || selectBody.ExceptionHandlingClauses.Count != 0 || selectBody.LocalVariables.Count != 0 ||
            !select.GetParameters().Select(p => p.ParameterType).SequenceEqual(
                new[] {plan.ReturnType, typeof(bool), typeof(int), typeof(int)}) ||
            select.ReturnType != type.GetNestedType("BodyWrite", BindingFlags.NonPublic) ||
            Enum.GetUnderlyingType(select.ReturnType) != typeof(byte) ||
            !Enum.GetNames(select.ReturnType).SequenceEqual(new[] {"Omit", "Combined", "Separate"}) ||
            !Enum.GetValues(select.ReturnType).Cast<object>().Select(Convert.ToInt32).SequenceEqual(new[] {0, 1, 2}))
            throw new InvalidDataException("Unexpected write selection signature or enum");
        Console.WriteLine(Convert.ToHexString(selectBody.GetILAsByteArray()!));
        return;
    }
    if (args[0] == "trailers")
    {
        var gate = type.GetMethod("UseTrailers", BindingFlags.Static | BindingFlags.NonPublic)!;
        var gateBody = gate.GetMethodBody()!;
        if (gate.IsGenericMethod || gateBody.ExceptionHandlingClauses.Count != 0 || gateBody.LocalVariables.Count != 0 ||
            !gate.GetParameters().Select(p => p.ParameterType).SequenceEqual(
                new[] {plan.ReturnType, typeof(bool), typeof(bool), typeof(bool)}) || gate.ReturnType != typeof(bool))
            throw new InvalidDataException("Unexpected trailer gate signature");
        Console.WriteLine(Convert.ToHexString(gateBody.GetILAsByteArray()!));
        return;
    }
    Console.WriteLine(Convert.ToHexString(planBody.GetILAsByteArray()!));
    return;
}

if (args is ["reset",var resetPath]) {
    var pub=Assembly.LoadFile(Path.GetFullPath(resetPath)).GetType("Wire",true)!
        .GetMethod("MayPublish",BindingFlags.Static|BindingFlags.NonPublic)!;
    var il=pub.GetMethodBody()!;
    if (pub.ReturnType!=typeof(bool) || pub.IsGenericMethod || il.ExceptionHandlingClauses.Count!=0 ||
        !pub.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[] {typeof(int),typeof(long)}))
        throw new InvalidDataException();
    Console.WriteLine(Convert.ToHexString(il.GetILAsByteArray()!));
    return;
}

if (args is ["request-fields",var assembly]) {
    var gate=Assembly.LoadFile(Path.GetFullPath(assembly)).GetType("Wire",true)!
        .GetMethod("RequestFields",BindingFlags.Static|BindingFlags.Public)!;
    var gateBody=gate.GetMethodBody()!;
    if (gate.ReturnType!=typeof(bool) || gate.IsGenericMethod || gateBody.ExceptionHandlingClauses.Count!=0 ||
        !gate.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[] {typeof(uint),typeof(bool)}))
        throw new InvalidDataException();
    Console.WriteLine(Convert.ToHexString(gateBody.GetILAsByteArray()!));
    return;
}

if (args is ["allow",var path]) {
    var type=Assembly.LoadFile(Path.GetFullPath(path)).GetType("MethodTable",true)!;
    var read=type.GetMethod("Allow", BindingFlags.Public|BindingFlags.Static)!;
    var storage=type.GetField("Methods", BindingFlags.NonPublic|BindingFlags.Static)!;
    var il=read.GetMethodBody()!;
    if (read.ReturnType!=typeof(string) || read.IsGenericMethod || !storage.IsInitOnly ||
        storage.FieldType!=typeof(string[]) || read.Module!=storage.Module ||
        !read.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[]{typeof(int)}) ||
        il.ExceptionHandlingClauses.Count!=0 || !BitConverter.IsLittleEndian)
        throw new InvalidDataException("Unexpected Allow metadata");
    Console.WriteLine(JsonSerializer.Serialize(new {
        code=Convert.ToHexString(il.GetILAsByteArray()!),
        token=Convert.ToHexString(BitConverter.GetBytes(storage.MetadataToken)),
        values=(string[])storage.GetValue(null)!
    }));
    return;
}

// #283. An async method is compiled either as its own runtime async body or
// as a generated state machine. Each extractor checks for the layout it reads.
// --async-body also reports which layout, module and method tokens it found.
static bool IsAsyncSelector(string name) => name is
    "RequestOnce" or "RequestLine" or "ReadRequestAsync" or "SendAsync" or
    "ProduceAsync" or "Exchange" or "Receive" or "Duplex" or "Send" or "Upload" or
    "ReadClientReplyAsync" or "PipelineAsync" or "SwitchAsync" or "HandoffAsync";

bool diagnostic = args is ["--async-body", ..];
if (diagnostic)
{
    if (args.Length != 3 || !(IsAsyncSelector(args[1]) || args[1] is "Session" or "Head" or "AcceptSwitch"))
    {
        Console.Error.WriteLine("Expected --async-body <supported async method> <assembly>.");
        Environment.ExitCode = 2;
        return;
    }
    args = args[1] switch
    {
        "Session" => [args[2]],
        "Head" => ["ordinary", args[2]],
        "AcceptSwitch" => ["switch", args[2]],
        _ => args[1..]
    };
}
// The line reader and the field and size decisions on the request path.
bool reading = args is ["read-path", "LineBytes" or "ReadLineBytes" or "TryBufferedLine" or "ReadMore" or "Fill"
    or "PayloadAvailable" or "Pump" or "ProtocolName" or "Field" or "Push" or "Finish", _];
if (reading) args = args[1..];
MethodInfo? declarationMethod = null;
bool runtimeAsync = false;
bool forward = args is ["forward", _];
bool upgradeFields = args is ["upgrade-fields" or "upgrade-token" or "upgrade-connection", _];
bool fixtureHeader=args is ["fixture-header",_];
bool buffered=args is ["buffered-body",_];
bool declaration=args is ["declaration" or "declaration-caller",_];
bool delivery=args is ["delivery",_];
bool switching=args is ["switch",_];
bool ordinary=args is ["ordinary",_];
bool step=args is ["step",_];
bool chunk=args is ["chunk",_];
bool separators = args is ["RequestSeparators" or "ParseRequestLine", _];
bool dispatch = args.Length == 2 && !reading && (IsAsyncSelector(args[0]) ||
    args[0] is "PrepareSwitch" or "OpenTunnelToAsync" or "ReadFailed" or "DisposeAsync" or "ProcessRequest");
var asm=Assembly.LoadFile(Path.GetFullPath(reading || separators || forward || upgradeFields || fixtureHeader || buffered || declaration || delivery || switching || ordinary || dispatch || step || chunk ? args[1] : args.Single()));
var wire=asm.GetType("Wire",true)!;
Dictionary<MemberInfo, string>? chunkCalls = null;
MethodInfo method;
if (reading) {
    var flags = BindingFlags.NonPublic | BindingFlags.DeclaredOnly |
        (args[0] is "ProtocolName" or "Field" ? BindingFlags.Static : BindingFlags.Instance);
    method = args[0] switch
    {
        "Field" => wire.GetMethods(flags).Single(m => m.Name == "Field" && m.GetParameters().Length == 3),
        "Push" or "Finish" => asm.GetType("Wire+TransferChain", true)!
            .GetMethod(args[0], BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly)!,
        _ => wire.GetMethod(args[0], flags)!
    };
    // An async method must hold its own body. A generated state machine would hide it.
    if (method.IsGenericMethod || method.GetCustomAttribute<AsyncStateMachineAttribute>() is not null)
        throw new InvalidDataException("Unexpected line reader");
} else if (separators) {
    method = wire.GetMethod(args[0], BindingFlags.Static | BindingFlags.NonPublic)!;
    var result = args[0] == "RequestSeparators" ? typeof((int, int)) : typeof((string, string, int));
    if (method.IsGenericMethod || method.ReturnType != result ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(ReadOnlySpan<byte>) }) ||
        method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0)
        throw new InvalidDataException("Unexpected request line reader");
} else if (forward) {
    method = wire.GetMethod("PrepareRequest", BindingFlags.Instance | BindingFlags.NonPublic)!;
    var request = asm.GetType("Http11.ClientRequest", true)!;
    if (method.IsGenericMethod || method.ReturnType != typeof(void) || !request.IsSealed ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), request, typeof(long) }))
        throw new InvalidDataException("Unexpected client request writer");
} else if (upgradeFields) {
    var negotiation = asm.GetType("Wire+Negotiation", true)!;
    method = negotiation.GetMethod("Upgrade", BindingFlags.Instance | BindingFlags.Public)!;
    if (!negotiation.IsValueType || method.IsGenericMethod || method.ReturnType != typeof(void) ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] {typeof(ReadOnlySpan<char>), typeof(string)}) ||
        !BitConverter.IsLittleEndian)
        throw new InvalidDataException("Unexpected Upgrade reader");
    if (args[0] == "upgrade-connection") {
        method = negotiation.GetMethod("Connection", BindingFlags.Instance | BindingFlags.Public)!;
        if (method.IsGenericMethod || method.ReturnType != typeof(void) ||
            !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(ReadOnlySpan<char>) }))
            throw new InvalidDataException("Unexpected Connection reader");
    }
    if (args[0] == "upgrade-token") {
        method = wire.GetMethod("Token", BindingFlags.NonPublic | BindingFlags.Static)!;
        if (method.IsGenericMethod || method.ReturnType != typeof(bool) ||
            !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(char) }))
            throw new InvalidDataException("Unexpected Upgrade token classifier");
    }
} else if (fixtureHeader) {
    var endpoint = asm.GetType("FixtureApplication", true)!;
    method = endpoint.GetMethod("ObserveHeader", BindingFlags.Public | BindingFlags.Instance)!;
    if (!endpoint.IsSealed || method.GetBaseDefinition().DeclaringType != asm.GetType("ServerApplication", true) ||
        method.ReturnType != typeof(void) || method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), typeof(string) }))
        throw new InvalidDataException("Unexpected fixture header observer");
} else if (buffered) {
    method = wire.GetMethod("BufferedLength", BindingFlags.NonPublic | BindingFlags.Static)!;
    var info = method.GetMethodBody()!;
    var parameters = method.GetParameters();
    if (method.IsGenericMethod || method.ReturnType != typeof(int) ||
        !parameters.Select(p => p.ParameterType).SequenceEqual(new[] {
            typeof(ReadOnlySpan<byte>), typeof(int), typeof(int).MakeByRefType() }) ||
        !parameters[2].IsOut ||
        info.ExceptionHandlingClauses.Count != 0 || info.LocalVariables.Count != 1 || info.LocalVariables[0].LocalType != typeof(int))
        throw new InvalidDataException("Unexpected buffered line method");
} else if (declaration) {
    var flags = BindingFlags.Static | BindingFlags.NonPublic;
    var append = wire.GetMethod("AppendDeclaredName", flags)!;
    var buffer = asm.GetType("Wire+ResponseBuffer", true)!;
    if (append.IsGenericMethod || append.ReturnType != typeof(void) ||
        !append.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { buffer.MakeByRefType(), typeof(int), typeof(string) }) ||
        append.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 || append.GetMethodBody()!.LocalVariables.Count != 0)
        throw new InvalidDataException("Unexpected declaration helper signature");
    var caller = wire.GetMethod("SerializeTrailers", BindingFlags.Instance | BindingFlags.NonPublic);
    var fields = typeof(List<>).MakeGenericType(asm.GetType("Http11.HttpField", true)!);
    if (caller is null || caller.IsGenericMethod || caller.ReturnType != typeof(void) ||
        !caller.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { fields, typeof(bool) }))
        throw new InvalidDataException("Unexpected trailer serializer signature");
    method = args[0] == "declaration" ? append : caller;
} else if (args is ["PrepareSwitch",_]) {
    method = wire.GetMethod("PrepareSwitch", BindingFlags.Instance | BindingFlags.NonPublic)!;
    if (method.IsGenericMethod || method.ReturnType != typeof(void) ||
        method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(Enumerable.Repeat(typeof(string), 3)))
        throw new InvalidDataException("Unexpected switch serializer");
} else if (args is ["OpenTunnelToAsync",_]) {
    method = asm.GetType("Http11.ClientConnection", true)!.GetMethod("OpenTunnelToAsync")!;
    if (method.IsGenericMethod || method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), typeof(System.Threading.CancellationToken) }))
        throw new InvalidDataException("Unexpected tunnel entry");
} else if (args is ["DisposeAsync",_]) {
    method=asm.GetType("Http11.ClientConnection",true)!.GetMethod("DisposeAsync")!;
    if (method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0) throw new InvalidDataException();
} else if (chunk) {
    method = wire.GetMethod("Chunk", BindingFlags.NonPublic | BindingFlags.Static)!;
    var reader = method.GetMethodBody()!;
    if (method.IsGenericMethod || method.ReturnType != typeof(long) || !BitConverter.IsLittleEndian ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(ReadOnlySpan<byte>) }) ||
        reader.ExceptionHandlingClauses.Count != 0 || reader.LocalVariables.Any(v => v.IsPinned) ||
        !reader.LocalVariables.Select(v => v.LocalType).SequenceEqual(new[] { typeof(ulong), typeof(int), typeof(int) }))
        throw new InvalidDataException("Unexpected chunk parser metadata");
    // Resolve the actual members, including the unsigned parser overload.
    // A matching method name in a different assembly is insufficient.
    var span = typeof(ReadOnlySpan<byte>);
    chunkCalls = new()
    {
        [span.GetProperty("IsEmpty")!.GetMethod!] = "isEmpty",
        [span.GetProperty("Item")!.GetMethod!] = "byteAt",
        [typeof(char).GetMethod("IsAsciiHexDigit", [typeof(char)])!] = "hexDigit",
        [typeof(InvalidDataException).GetConstructor(Type.EmptyTypes)!] = "invalid",
        [typeof(System.Buffers.Text.Utf8Parser).GetMethod("TryParse",
            [span, typeof(ulong).MakeByRefType(), typeof(int).MakeByRefType(), typeof(char)])!] = "tryParse",
        [asm.GetType("Wire+Rejection", true)!.GetConstructor([typeof(int)])!] = "rejection",
        [asm.GetType("ExtClassTable", true)!.GetMethod("Step")!] = "classifyByte",
        [asm.GetType("ExtensionTable", true)!.GetMethod("Step")!] = "advance",
        [span.GetProperty("Length")!.GetMethod!] = "length",
    };
} else if (step) {
    method=asm.GetType("Gate",true)!.GetMethod("Step",BindingFlags.Public|BindingFlags.Static)!;
    if (method.ReturnType!=typeof(int) || method.GetMethodBody()!.ExceptionHandlingClauses.Count!=0 ||
        !method.GetParameters().Select(p=>p.ParameterType).SequenceEqual(new[]{typeof(bool),typeof(int),typeof(int)}))
        throw new InvalidDataException();
} else if (dispatch && args[0] == "ReadFailed") {
    var reader = asm.GetType("Http11.HttpRequestBody", true)!;
    method = reader.GetProperty("Failed", BindingFlags.Instance | BindingFlags.NonPublic)!.GetMethod!;
    if (!reader.IsSealed || method.ReturnType != typeof(bool) || method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0)
        throw new InvalidDataException("Unexpected upload failure check");
} else if (delivery) {
    method=wire.GetMethod("PublishPartial",BindingFlags.NonPublic|BindingFlags.Static)!;
} else {
    var sessionName=dispatch ? args[0] : switching ? "AcceptSwitch" : ordinary ? "Head" : "Session";
    var visibility=sessionName=="Upload" ? BindingFlags.Public|BindingFlags.Instance : sessionName is "RequestOnce" or "Exchange" ? BindingFlags.Public|BindingFlags.Static :
        BindingFlags.NonPublic|BindingFlags.Instance;
    var owner = sessionName switch {
        "HandoffAsync" => asm.GetType("Http11.ClientConnection", true)!,
        "SendAsync" or "ProduceAsync" => asm.GetType("Http11.HttpResponseBody", true)!,
        _ => wire
    };
    var session = owner.GetMethod(sessionName, visibility | BindingFlags.DeclaredOnly);
    if (session is null)
    {
        Console.Error.WriteLine($"Missing async method {owner}.{sessionName}.");
        Environment.ExitCode = 2;
        return;
    }
    declarationMethod = session;
    runtimeAsync = (session.GetMethodImplementationFlags() & MethodImplAttributes.Async) != 0;
    var machine = session.GetCustomAttribute<AsyncStateMachineAttribute>()?.StateMachineType;
    if (runtimeAsync == (machine is not null))
    {
        Console.Error.WriteLine($"Missing or ambiguous async metadata for {owner}.{sessionName}.");
        Environment.ExitCode = 2;
        return;
    }
    // The implementation flag says that the declaration holds its own body.
    if (machine is null) method = session;
    else
    {
        if (machine.Module != session.Module || machine.DeclaringType != owner)
            throw new InvalidDataException("Unexpected async state machine owner");
        var map = machine.GetInterfaceMap(typeof(IAsyncStateMachine));
        method = map.TargetMethods[Array.FindIndex(map.InterfaceMethods,
            m => m.Name == nameof(IAsyncStateMachine.MoveNext))];
        if (method.DeclaringType != machine)
            throw new InvalidDataException("Unexpected MoveNext implementation");
    }
}
var body=method.GetMethodBody() ?? throw new InvalidDataException("Missing method body");
var bytes=body.GetILAsByteArray() ?? throw new InvalidDataException("Missing method IL");
var ops=typeof(OpCodes).GetFields(BindingFlags.Static|BindingFlags.Public)
    .Select(f=>(OpCode)f.GetValue(null)!).ToDictionary(o=>o.Value);
// A runtime-async body keeps its state in ordinary locals. Name them from the
// portable PDB beside the assembly, so an extractor can ask for status rather
// than a slot number. A name only selects a slot. Lean still checks the bytes.
var names=new Dictionary<int,string>();
var symbols=Path.ChangeExtension(method.Module.FullyQualifiedName,".pdb");
if (File.Exists(symbols)) {
    using var provider=MetadataReaderProvider.FromPortablePdbStream(File.OpenRead(symbols));
    var pdb=provider.GetMetadataReader();
    var debug=MetadataTokens.MethodDebugInformationHandle(method.MetadataToken & 0xffffff);
    foreach (var handle in pdb.GetLocalScopes(debug.ToDefinitionHandle()))
        foreach (var local in pdb.GetLocalScope(handle).GetLocalVariables()) {
            var variable=pdb.GetLocalVariable(local);
            // Two scopes can share a slot. Then the name does not identify it.
            var name=pdb.GetString(variable.Name);
            names[variable.Index]=names.TryGetValue(variable.Index,out var old) && old!=name ? old+"|"+name : name;
        }
}
string? Slot(OpCode op,int pc) {
    var m=System.Text.RegularExpressions.Regex.Match(op.Name!,@"^(ld|st)(arg|loc)(a?)(?:\.(\d|s))?$");
    if (!m.Success) return null;
    int index=m.Groups[4].Value switch { "s"=>bytes[pc], ""=>BitConverter.ToUInt16(bytes,pc), var digit=>int.Parse(digit) };
    if (m.Groups[2].Value=="loc")
        return body.LocalVariables[index].LocalType+" "+names.GetValueOrDefault(index,"#"+index);
    if (!method.IsStatic && index--==0) return "this";
    var parameter=method.GetParameters()[index];
    return parameter.ParameterType+" "+parameter.Name;
}
var rows=new List<object>();
for(int pc=0;pc<bytes.Length;) {
    int start=pc;
    int code=bytes[pc++];
    if(code==0xfe) code=0xfe00|bytes[pc++];
    var op=ops[unchecked((short)code)];
    int width=op.OperandType switch {
        OperandType.InlineNone=>0,
        OperandType.ShortInlineI or OperandType.ShortInlineVar or OperandType.ShortInlineBrTarget=>1,
        OperandType.InlineVar=>2,
        OperandType.InlineI8 or OperandType.InlineR=>8,
        OperandType.InlineSwitch=>checked(4+4*BitConverter.ToInt32(bytes,pc)),
        OperandType.InlineI or OperandType.InlineBrTarget or OperandType.InlineMethod or
        OperandType.InlineField or OperandType.InlineType or OperandType.InlineString or
        OperandType.InlineSig or OperandType.InlineTok or OperandType.ShortInlineR=>4,
        _=>throw new InvalidDataException()
    };
    int end=checked(pc+width);
    var targets=new List<int>();
    string? symbol=null;
    if(op.OperandType==OperandType.InlineSwitch) {
        for(int j=pc+4;j<end;j+=4) targets.Add(end+BitConverter.ToInt32(bytes,j));
    } else if(op.OperandType==OperandType.ShortInlineBrTarget) targets.Add(end+(sbyte)bytes[pc]);
    else if(op.OperandType==OperandType.InlineBrTarget) targets.Add(end+BitConverter.ToInt32(bytes,pc));
    else if(op.OperandType==OperandType.InlineString) symbol=method.Module.ResolveString(BitConverter.ToInt32(bytes,pc));
    else if(op.OperandType==OperandType.InlineType) symbol=method.Module.ResolveType(BitConverter.ToInt32(bytes,pc)).FullName;
    else if(op.OperandType is OperandType.InlineMethod or OperandType.InlineField) {
        var member=method.Module.ResolveMember(BitConverter.ToInt32(bytes,pc))!;
        if (args is ["declaration" or "ProtocolName", _] && op == OpCodes.Ldsflda) {
            // Read the UTF-8 literal from the same RVA field used by the span constructor.
            if (member is not FieldInfo field || field.Module != method.Module ||
                !field.IsStatic || !field.IsInitOnly || (field.Attributes & FieldAttributes.HasFieldRVA) == 0)
                throw new InvalidDataException("Unexpected declaration literal field");
            var literal = RuntimeHelpers.CreateSpan<byte>(field.FieldHandle);
            if ((args[0] == "declaration" && literal.Length != 3) ||
                literal.Length < 2 || literal[^1] != 0 || !System.Text.Ascii.IsValid(literal))
                throw new InvalidDataException("Expected an ASCII literal and a null terminator");
            symbol = Convert.ToHexString(literal[..^1]);
        }
        else if (reading && args[0] == "PayloadAvailable" &&
                 member == typeof(char).GetMethod("IsAsciiHexDigit", [typeof(char)]))
            symbol = "runtime.hexDigit";
        else if (chunkCalls == null) symbol=member.DeclaringType+"::"+member;
        else if (!chunkCalls.TryGetValue(member, out symbol))
            throw new InvalidDataException($"Unexpected chunk call at {start}: {member}");
    }
    rows.Add(new {start,end,name=op.Name,flow=op.FlowControl.ToString(),targets,symbol,slot=Slot(op,pc)});
    pc=end;
}
if (chunk) {
    // Selector.execute checks ldsfld and the remaining Step bytes in Lean.
    // Compare the two builds modulo only the resolved Cells operand.
    object Table(string name, int arity, int size)
    {
        var type = asm.GetType(name, true)!;
        var lookup = type.GetMethod("Step", BindingFlags.Public | BindingFlags.Static)!;
        var field = type.GetField("Cells", BindingFlags.NonPublic | BindingFlags.Static)!;
        var il = lookup.GetMethodBody()!;
        var code = il.GetILAsByteArray()!;
        if (lookup.IsGenericMethod || lookup.ReturnType != typeof(int) ||
            !lookup.GetParameters().Select(p => p.ParameterType).SequenceEqual(Enumerable.Repeat(typeof(int), arity)) ||
            il.ExceptionHandlingClauses.Count != 0 || il.LocalVariables.Count != 0 ||
            field.Module != lookup.Module || !field.IsInitOnly || field.FieldType != typeof(int[]) ||
            field.GetValue(null) is not int[] cells || cells.Length != size ||
            code.Length < 5 || code[0] != OpCodes.Ldsfld.Value ||
            lookup.Module.ResolveField(BitConverter.ToInt32(code, 1)) != field)
            throw new InvalidDataException($"Unexpected {name} lookup");
        return new { code = Convert.ToHexString(code), cells, il.MaxStackSize, il.InitLocals };
    }
    Console.WriteLine(JsonSerializer.Serialize(new {
        bytes = Convert.ToHexString(bytes), rows, body.MaxStackSize, body.InitLocals,
        locals = body.LocalVariables.Select(v => v.LocalType.FullName),
        classes = Table("ExtClassTable", 1, 256), transitions = Table("ExtensionTable", 2, 100)
    }));
    return;
}
if (upgradeFields && args[0] != "upgrade-fields") {
    if (args[0] == "upgrade-token" && (body.ExceptionHandlingClauses.Count != 0 || body.LocalVariables.Count != 0))
        throw new InvalidDataException("Unexpected token classifier body");
    Console.WriteLine(JsonSerializer.Serialize(new { bytes = Convert.ToHexString(bytes), rows }));
    return;
}
if (upgradeFields) {
    var counter = method.DeclaringType!.GetField("emptyProtocols", BindingFlags.Instance | BindingFlags.NonPublic)!;
    if (counter.FieldType != typeof(int) || counter.Module != method.Module)
        throw new InvalidDataException("Unexpected Upgrade quota");
    Console.WriteLine(JsonSerializer.Serialize(new {
        bytes = Convert.ToHexString(bytes), rows, counter = counter.MetadataToken,
        handlers = body.ExceptionHandlingClauses.Select(c => new {
            kind = c.Flags.ToString(), c.TryOffset, c.TryLength, c.HandlerOffset, c.HandlerLength
        }),
        locals = body.LocalVariables.Select(v => v.LocalType.FullName)
    }));
    return;
}
var roots=new List<int> {0};
foreach(var clause in body.ExceptionHandlingClauses) {
    roots.Add(clause.HandlerOffset);
    if(clause.Flags==ExceptionHandlingClauseOptions.Filter) roots.Add(clause.FilterOffset);
}
if (diagnostic)
{
    var source = declarationMethod ?? throw new InvalidDataException("Expected an async declaration");
    Console.WriteLine(JsonSerializer.Serialize(new {
        layout = runtimeAsync ? "runtime" : "state-machine",
        module = source.Module.ModuleVersionId,
        declaration = new { owner = source.DeclaringType!.FullName, name = source.Name,
                            token = source.MetadataToken, flags = (int)source.GetMethodImplementationFlags() },
        body = new { owner = method.DeclaringType!.FullName, name = method.Name, token = method.MetadataToken,
                     bytes = Convert.ToHexString(bytes), rows, roots,
                     locals = body.LocalVariables.Select(v => v.LocalType.FullName) }
    }));
    return;
}
if (forward) {
    var select = wire.GetMethod("SelectAuthority", BindingFlags.Public | BindingFlags.Static)!;
    var code = select.GetMethodBody()!;
    if (select.IsGenericMethod || select.ReturnType != typeof(string) || code.LocalVariables.Count != 0 ||
        !select.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), typeof(string) }) ||
        code.ExceptionHandlingClauses.Count != 0 || !BitConverter.IsLittleEndian)
        throw new InvalidDataException("Unexpected authority selector");
    Console.WriteLine(JsonSerializer.Serialize(new {
        bytes = Convert.ToHexString(bytes), rows, roots, selector = Convert.ToHexString(code.GetILAsByteArray()!),
        token = select.MetadataToken
    }));
    return;
}
if (buffered || declaration || args is ["PrepareSwitch" or "OpenTunnelToAsync",_]) {
    Console.WriteLine(JsonSerializer.Serialize(new { bytes=Convert.ToHexString(bytes), rows }));
    return;
}
if (delivery) {
    var fits=wire.GetMethod("Fits",BindingFlags.NonPublic|BindingFlags.Static)!;
    var emit=wire.GetMethod("Emit",BindingFlags.NonPublic|BindingFlags.Static)!;
    Type i=typeof(int), flag=typeof(bool), cancel=typeof(System.Threading.CancellationToken);
    Type stream=typeof(Stream), stage=asm.GetType("BodyBuffer",true)!, task=typeof(System.Threading.Tasks.Task);
    var lengthGetter=stage.GetProperty("Length",BindingFlags.Public|BindingFlags.Instance|BindingFlags.DeclaredOnly)?.GetGetMethod();
    if (!stage.IsClass || !stage.IsSealed || stage.Module!=method.Module || lengthGetter is null ||
        lengthGetter.ReturnType!=typeof(long) || lengthGetter.GetParameters().Length!=0)
        throw new InvalidDataException("Unexpected body buffer length getter");
    void Signature(MethodInfo m,Type result,params Type[] args) {
        if (!m.IsStatic || m.IsGenericMethod || m.Module!=method.Module || m.ReturnType!=result ||
            !m.GetParameters().Select(p=>p.ParameterType).SequenceEqual(args))
            throw new InvalidDataException("Delivery signature changed");
    }
    Signature(method,task,stream,stage,i,i,i,i,i,flag,cancel);
    Signature(fits,flag,i,i,i,i,typeof(long),i,flag);
    Signature(emit,task,stream,stage,i,i,i,cancel);
    var check=fits.GetMethodBody()!;
    if (!BitConverter.IsLittleEndian || body.ExceptionHandlingClauses.Count!=0 ||
        check.ExceptionHandlingClauses.Count!=0 || body.LocalVariables.Count!=0 ||
        check.LocalVariables.Count!=0 || body.MaxStackSize<7 || check.MaxStackSize<2)
        throw new InvalidDataException("Unexpected guard metadata");
    string Reference(int offset,MethodBase expected) {
        if (method.Module.ResolveMethod(BitConverter.ToInt32(bytes,offset))!=expected)
            throw new InvalidDataException("Unexpected call target");
        return Convert.ToHexString(bytes,offset,4);
    }
    Console.WriteLine(JsonSerializer.Serialize(new {
        caller=Convert.ToHexString(bytes),
        check=Convert.ToHexString(check.GetILAsByteArray()!),
        length=Reference(8,lengthGetter),
        fits=Reference(17,fits),
        error=Reference(24,typeof(InvalidDataException).GetConstructor(Type.EmptyTypes)!),
        emit=Reference(43,emit)
    }));
    return;
}
if (separators || ordinary || (dispatch && args[0] is not ("RequestLine" or "ProcessRequest")) || step) {
    var options=asm.GetType("Wire+Negotiation",true)!;
    int Flag(string name) {
        var field=options.GetField(name,BindingFlags.Public|BindingFlags.Instance)!;
        if (field.FieldType!=typeof(bool) || field.Module!=method.Module || !BitConverter.IsLittleEndian)
            throw new InvalidDataException();
        return field.MetadataToken;
    }
    Console.WriteLine(JsonSerializer.Serialize(new {
        bytes=Convert.ToHexString(bytes),rows,roots,locals=body.LocalVariables.Select(v => v.LocalType.FullName),
        closing=Flag("Closing"),nomination=Flag("Nominated")
    }));
    return;
}
if (reading && args[0] == "PayloadAvailable") {
    var digits = Enumerable.Range(0, 256).Where(b => char.IsAsciiHexDigit((char)b));
    Console.WriteLine(JsonSerializer.Serialize(new {bytes = Convert.ToHexString(bytes), rows, roots, digits}));
    return;
}
if (switching) {
    var negotiation=asm.GetType("Wire+Negotiation",true)!;
    var selected=negotiation.GetProperty("Selected")!.GetMethod!;
    var slot=negotiation.GetField("protocols",BindingFlags.Instance|BindingFlags.NonPublic)!;
    var nominated=negotiation.GetField("Nominated")!;
    var getter=selected.GetMethodBody()!;
    if(slot.FieldType!=typeof(int) || nominated.FieldType!=typeof(bool) ||
       selected.ReturnType!=typeof(bool) || selected.IsStatic || !negotiation.IsValueType ||
       getter.ExceptionHandlingClauses.Count!=0 || !BitConverter.IsLittleEndian)
        throw new InvalidDataException();
    Console.WriteLine(JsonSerializer.Serialize(new {
        bytes=Convert.ToHexString(bytes),rows,roots,
        selected=selected.MetadataToken,slot=slot.MetadataToken,nominated=nominated.MetadataToken,
        getter=Convert.ToHexString(getter.GetILAsByteArray()!)
    }));
    return;
}
var lookup=asm.GetType("Capability",true)!.GetMethod("Lookup",new[]{typeof(int),typeof(int)})!;
var rejection=asm.GetType("Wire+Rejection",true)!.GetConstructor(new[]{typeof(int)})!;
if(!lookup.IsStatic || lookup.ReturnType!=typeof(int) || lookup.Module!=method.Module ||
   rejection.Module!=method.Module) throw new InvalidDataException();
Console.WriteLine(JsonSerializer.Serialize(new {
    bytes=Convert.ToHexString(bytes),rows,roots,
    locals=body.LocalVariables.Select(v => v.LocalType.FullName),
    finalizers=body.ExceptionHandlingClauses.Where(c=>c.Flags==ExceptionHandlingClauseOptions.Finally)
        .Select(c=>new {c.TryOffset,c.TryLength,c.HandlerOffset,c.HandlerLength}),
    catches=body.ExceptionHandlingClauses.Where(c=>c.Flags==ExceptionHandlingClauseOptions.Clause)
        .Select(c=>new {c.TryOffset,c.TryLength,c.HandlerOffset,c.HandlerLength,type=c.CatchType!.FullName}),
    filters=body.ExceptionHandlingClauses.Where(c=>c.Flags==ExceptionHandlingClauseOptions.Filter)
        .Select(c=>new {c.TryOffset,c.TryLength,c.FilterOffset,c.HandlerOffset,c.HandlerLength}),
    lookup=lookup.MetadataToken, rejection=rejection.MetadataToken
}));
