using System.Buffers.Binary;
using System.Reflection;
using System.Reflection.Emit;
using static System.Reflection.Emit.OpCodes;

// Restricted decoder for the .NET 11 Release method. Reject unfamiliar
// lowerings rather than guessing that a different instruction is equivalent.
var budget = Assembly.LoadFrom(args[0]).GetType("Http11.RequestBodyBudget", true)!;
const BindingFlags flags = BindingFlags.DeclaredOnly | BindingFlags.NonPublic | BindingFlags.Instance;
var field = budget.GetField("_available", flags)!;
var method = budget.GetMethod("TryReserve", flags, [typeof(int)])!;
var body = method.GetMethodBody()!;
var code = body.GetILAsByteArray()!;
int pc = 0;
var i8 = typeof(long);
var address = i8.MakeByRefType();

void Require(bool valid, string expected)
{
    if (!valid) throw new InvalidDataException($"IL_{pc:X4} expected {expected}");
}

void Ops(params OpCode[] instructions)
{
    foreach (var op in instructions)
    {
        Require(op.Size == 1 && pc < code.Length && code[pc] == op.Value, op.Name!);
        pc++;
    }
}

void Reference(OpCode op, MemberInfo expected)
{
    Ops(op);
    int token = BinaryPrimitives.ReadInt32LittleEndian(code.AsSpan(pc, 4));
    Require(expected.Equals(method.Module.ResolveMember(token)), expected.Name);
    pc += 4;
}

int Branch(OpCode op)
{
    Ops(op);
    int displacement = (sbyte)code[pc++];
    return pc + displacement;
}

try
{
    Require(field.FieldType == i8 && method.ReturnType == typeof(bool) &&
            method.GetParameters()[0].ParameterType == typeof(int) && !method.IsGenericMethod &&
            body.ExceptionHandlingClauses.Count == 0 &&
            body.LocalVariables.All(v => v.LocalType == i8 && !v.IsPinned), "plain Int64 locals and field");

    Ops(Ldarg_0);
    Reference(Ldflda, field);
    Reference(Call, typeof(Volatile).GetMethod("Read", [address])!);
    Ops(Stloc_0);
    int guard = Branch(Br_S);

    int attempt = pc;
    Ops(Ldarg_0);
    Reference(Ldflda, field);
    Ops(Ldloc_0, Ldarg_1, Conv_I8, Sub, Ldloc_0);
    Reference(Call, typeof(Interlocked).GetMethod("CompareExchange", [address, i8, i8])!);
    Ops(Stloc_1, Ldloc_1, Ldloc_0);
    int lost = Branch(Bne_Un_S);
    Ops(Ldc_I4_1, Ret);

    Require(pc == lost, "lost CAS to update free");
    Ops(Ldloc_1, Stloc_0);
    Require(pc == guard, "initial and retry guard");
    Ops(Ldloc_0, Ldarg_1, Conv_I8);
    Require(Branch(Bge_S) == attempt, "signed free >= bytes to CAS");
    Ops(Ldc_I4_0, Ret);
    Require(pc == code.Length && body.LocalVariables.Count == 2, "end of retry loop with two locals");
    Console.WriteLine($"TryReserve verified {pc} IL bytes");
    return 0;
}
catch (InvalidDataException error)
{
    Console.WriteLine("TryReserve mismatch " + error.Message);
    return 1;
}
