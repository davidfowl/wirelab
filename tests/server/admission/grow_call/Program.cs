using System.Buffers.Binary;
using System.Reflection;

// Metadata tokens are local to each build. Resolve every reference before
// giving it a stable four-byte tag. Keep offsets and branch distances intact.
const BindingFlags Instance = BindingFlags.Instance | BindingFlags.NonPublic;
const BindingFlags Static = BindingFlags.Static | BindingFlags.NonPublic;
var buffer = Assembly.LoadFile(Path.GetFullPath(args[0])).GetType("BodyBuffer", true)!;
var blocks = buffer.Assembly.GetType("BodyBlocks", true)!;
var grow = Method("Grow", Instance, typeof(void), typeof(int));
var body = grow.GetMethodBody()!;
var types = body.LocalVariables.Select(v => v.LocalType);
if (body.ExceptionHandlingClauses.Count != 0 || body.LocalVariables.Any(v => v.IsPinned) ||
    !types.SequenceEqual([typeof(int), typeof(byte[]), typeof(List<byte[]>)]))
    throw new InvalidDataException("Unexpected Grow locals or handlers");
var members = new Dictionary<MemberInfo, int>
{
    [Field("count", typeof(int))] = 1,
    [Field("pooled", typeof(bool))] = 2,
    // 3 is the literal used by the exception constructor.
    [typeof(InvalidOperationException).GetConstructor([typeof(string)])!] = 4,
    [Method("CanMaterialize", Static, typeof(bool), typeof(int), typeof(int))] = 5,
    [Method("Materialize", Instance, typeof(void), typeof(int))] = 6,
    [typeof(Math).GetMethod("Clamp", [typeof(int), typeof(int), typeof(int)])!] = 7,
    [blocks.GetProperty("Shared", Static)!.GetMethod!] = 8,
    [blocks.GetMethod("Rent", [typeof(int)])!] = 9,
    [Field("full", typeof(List<byte[]>))] = 10,
    [typeof(List<byte[]>).GetConstructor(Type.EmptyTypes)!] = 11,
    [Field("tail", typeof(byte[]))] = 12,
    [typeof(List<byte[]>).GetMethod("Add", [typeof(byte[])])!] = 13,
    [Field("used", typeof(int))] = 14
};

var code = body.GetILAsByteArray()!;
for (int i = 0; i < code.Length;)
{
    byte op = code[i++];
    switch (op)
    {
        case 0x28 or 0x6f or 0x72 or 0x73 or 0x7b or 0x7d:
            var operand = code.AsSpan(i, 4);
            int token = BinaryPrimitives.ReadInt32LittleEndian(operand);
            int tag = op == 0x72
                ? grow.Module.ResolveString(token) == "Body already materialized" ? 3 : throw new InvalidDataException()
                : members[grow.Module.ResolveMember(token)!];
            BinaryPrimitives.WriteInt32LittleEndian(operand, tag);
            i += 4;
            break;
        case 0x20: i += 4; break; // ldc.i4
        case 0x2c or 0x2d: i++; break; // short conditional branch
        case 0x02 or 0x03 or 0x06 or 0x07 or 0x08 or 0x0a or 0x0b or 0x0c or
             0x16 or 0x17 or 0x25 or 0x26 or 0x2a or 0x58 or 0x7a: break;
        default: throw new InvalidDataException($"Unexpected Grow instruction {op:x2}");
    }
}

// Pin the entire rental path. This excludes a second call to Materialize
// after the branch. The proof stops at entry to this path.
byte[] rent = Convert.FromHexString(
    "027B010000002000200000200000020028070000000A2808000000066F090000000B" +
    "027B010000002C23027B0A000000252D0F2602730B000000250C7D0A00000008" +
    "027B0C0000006F0D00000002077D0C00000002167D0E00000002177D020000002A");
if (!code.AsSpan().EndsWith(rent)) throw new InvalidDataException("Unexpected Grow rental path");
if (args[1] != "skip")
{
    try { Boundary.Check(buffer, args[1]); }
    catch (InvalidOperationException failure)
    {
        Console.Error.WriteLine(failure.Message);
        Environment.ExitCode = 1;
        return;
    }
    Console.WriteLine($"Boundary passed ({args[1]})");
}
Console.WriteLine(Convert.ToHexString(code.AsSpan(0, code.Length - rent.Length)));

FieldInfo Field(string name, Type type)
{
    var field = buffer.GetField(name, Instance)!;
    if (field.DeclaringType != buffer || field.FieldType != type) throw new InvalidDataException(name);
    return field;
}

MethodInfo Method(string name, BindingFlags flags, Type result, params Type[] parameters)
{
    var method = buffer.GetMethod(name, flags)!;
    if (method.DeclaringType != buffer || method.IsGenericMethod || method.ReturnType != result ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(parameters))
        throw new InvalidDataException(name);
    return method;
}
