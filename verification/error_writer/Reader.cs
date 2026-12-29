// Resolve member identities, never run the inspected server. Lean checks
// opcodes, operand positions and branch displacements on the original bytes.
using System.Buffers;
using System.Buffers.Text;
using System.Reflection;
using System.Runtime.CompilerServices;

if (!BitConverter.IsLittleEndian) throw new PlatformNotSupportedException();
var assembly = Assembly.LoadFile(Path.GetFullPath(args.Single()));
var wire = assembly.GetType("Wire", true)!;
var buffer = assembly.GetType("Wire+ResponseBuffer", true)!;
var rejection = assembly.GetType("Wire+Rejection", true)!;
var module = wire.Module;
const BindingFlags members = BindingFlags.Instance | BindingFlags.NonPublic |
                             BindingFlags.Public | BindingFlags.DeclaredOnly;
if (!buffer.IsValueType || !wire.IsSealed || buffer.Module != module) throw new InvalidDataException();

Console.WriteLine("namespace WriterBytes");
void Emit(string name, byte[] bytes) =>
    Console.WriteLine($"def {name} : List Nat := [{string.Join(",", bytes)}]");

MethodInfo Method(Type owner, string name, Type result, params Type[] parameters)
{
    var method = owner.GetMethod(name, members, parameters)!;
    if (method.IsGenericMethod || method.IsVirtual || method.ReturnType != result)
        throw new InvalidDataException(name);
    Emit(name + "Token", BitConverter.GetBytes(method.MetadataToken));
    return method;
}

void Field(Type owner, string name, Type type, string label)
{
    var field = owner.GetField(name, members)!;
    if (field.FieldType != type) throw new InvalidDataException(name);
    Emit(label, BitConverter.GetBytes(field.MetadataToken));
}

byte[] Code(MethodBase method, params Type[] locals)
{
    var body = method.GetMethodBody()!;
    if (body.ExceptionHandlingClauses.Count != 0 ||
        !body.LocalVariables.Select(v => v.LocalType).SequenceEqual(locals))
        throw new InvalidDataException(method.Name);
    var bytes = body.GetILAsByteArray()!;
    Emit((method.IsConstructor ? "ctor" : method.Name) + "Code", bytes);
    return bytes;
}

void External(byte[] bytes, int pc, string name, MethodBase expected)
{
    var token = BitConverter.ToInt32(bytes, pc + 1);
    if (module.ResolveMethod(token) != expected) throw new InvalidDataException(name);
    Emit(name, BitConverter.GetBytes(token));
}

// UTF-8 literals use ldsflda on a compiler-generated RVA field, followed
// by a length and the ReadOnlySpan<byte> constructor. Keep the terminator
// for Lean to check independently against the length on the stack.
void Literal(byte[] bytes, int pc, string name)
{
    var token = BitConverter.ToInt32(bytes, pc + 1);
    var field = module.ResolveField(token)!;
    if (field.Module != module || !field.IsStatic || !field.IsInitOnly ||
        (field.Attributes & FieldAttributes.HasFieldRVA) == 0)
        throw new InvalidDataException(name);
    Emit(name + "Token", BitConverter.GetBytes(token));
    Emit(name + "Data", RuntimeHelpers.CreateSpan<byte>(field.FieldHandle).ToArray());
}

if (!rejection.IsSealed || rejection.BaseType != typeof(Exception) || rejection.Module != module)
    throw new InvalidDataException("Unexpected Rejection");
Field(rejection, "<status>P", typeof(int), "savedStatus");
var constructor = Code(rejection.GetConstructor([typeof(int)])!);
External(constructor, 8, "baseCtor", typeof(Exception).GetConstructor(Type.EmptyTypes)!);
Code(Method(rejection, "get_Status", typeof(int)));
Field(wire, "output", buffer, "output");
Field(wire, "<transport>P", typeof(Stream), "transport");
Field(wire, "<token>P", typeof(CancellationToken), "cancellation");
Field(buffer, "storage", typeof(byte[]), "storage");
var error = Code(Method(wire, "WriteError", typeof(ValueTask), typeof(int)));
var begin = Code(Method(buffer, "StartError", typeof(void), typeof(int), typeof(int)));
var start = Code(Method(buffer, "Start", typeof(void), typeof(int), typeof(bool)), typeof(int));
var number = Code(Method(buffer, "Number", typeof(void), typeof(long), typeof(char)), typeof(int));
var append = Code(Method(buffer, "Append", typeof(void), typeof(ReadOnlySpan<byte>)));
var written = Code(Method(buffer, "get_Written", typeof(ReadOnlyMemory<byte>)));
var send = Code(Method(wire, "WriteBytes", typeof(ValueTask), typeof(ReadOnlyMemory<byte>)));
Method(buffer, "Reset", typeof(void));
Method(buffer, "Reserve", typeof(Span<byte>), typeof(int));
Field(buffer, "<Count>k__BackingField", typeof(int), "used");
Code(Method(buffer, "get_Count", typeof(int)));
Code(Method(buffer, "set_Count", typeof(void), typeof(int)));

Literal(error, 23, "fields");
Literal(start, 1, "protocol");
Literal(start, 37, "date");
Literal(start, 51, "ok");
Literal(start, 126, "newline");
Literal(start, 139, "close");
External(error, 30, "spanCtor",
    typeof(ReadOnlySpan<byte>).GetConstructor([typeof(void).MakePointerType(), typeof(int)])!);
External(begin, 15, "pool", typeof(ArrayPool<byte>).GetProperty("Shared")!.GetMethod!);
External(begin, 21, "rent", typeof(ArrayPool<byte>).GetMethod("Rent", [typeof(int)])!);
External(start, 68, "utcNow", typeof(DateTime).GetProperty("UtcNow")!.GetMethod!);
External(start, 85, "standard", typeof(StandardFormat).GetMethod("op_Implicit", [typeof(char)])!);
External(start, 102, "invalidData", typeof(InvalidDataException).GetConstructor(Type.EmptyTypes)!);
MethodInfo Format(Type type) => typeof(Utf8Formatter).GetMethod("TryFormat",
    [type, typeof(Span<byte>), typeof(int).MakeByRefType(), typeof(StandardFormat)])!;
External(start, 90, "formatDate", Format(typeof(DateTime)));
External(number, 17, "formatInt", Format(typeof(long)));
External(append, 5, "size", typeof(ReadOnlySpan<byte>).GetProperty("Length")!.GetMethod!);
External(append, 15, "copy", typeof(ReadOnlySpan<byte>).GetMethod("CopyTo", [typeof(Span<byte>)])!);
var asMemory = typeof(MemoryExtensions).GetMethods().Single(m => m.Name == "AsMemory" &&
    m.IsGenericMethodDefinition && m.GetParameters().Length == 3 && m.GetParameters()[0].ParameterType.IsArray);
External(written, 13, "slice", asMemory.MakeGenericMethod(typeof(byte)));
External(written, 18, "readOnly", typeof(Memory<byte>).GetMethod("op_Implicit", [typeof(Memory<byte>)])!);
External(send, 13, "writeAsync",
    typeof(Stream).GetMethod("WriteAsync", [typeof(ReadOnlyMemory<byte>), typeof(CancellationToken)])!);
Console.WriteLine("end WriterBytes");
