using System;
using System.IO;
using System.Linq;

// The verification tools read compiled method bodies and generated tables
// from this exact executable. No HTTP traffic goes through these commands.
static class Diagnostics
{
    public static int Run(string[] args)
    {
        if (args is ["authority-cil"])
        {
            var method = typeof(Wire).GetMethod(nameof(Wire.SelectAuthority))!;
            var body = method.GetMethodBody()!;
            if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
                method.ReturnType != typeof(string) ||
                !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), typeof(string) }))
                throw new InvalidDataException("Unexpected authority metadata");
            Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
            return 0;
        }
        if (args is ["retry-cil"])
        {
            foreach (string name in new[] { nameof(RetryWindow.IsReplay), nameof(RetryWindow.Preserve) })
            {
                var method = typeof(RetryWindow).GetMethod(name)!;
                var body = method.GetMethodBody()!;
                if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
                    method.ReturnType != (name == nameof(RetryWindow.IsReplay) ? typeof(bool) : typeof(uint)) ||
                    !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(uint), typeof(uint) }))
                    throw new InvalidDataException("Unexpected retry metadata");
                Console.WriteLine(name + " " + Convert.ToHexString(body.GetILAsByteArray()!));
            }
            return 0;
        }
        if (args is ["quota-cil"])
        {
            foreach (var name in new[] { nameof(Quota.Admit), nameof(Quota.AllowReuse), nameof(Quota.Debit) })
            {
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

        if (args is ["cil"])
        {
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
            foreach (var type in new[] { typeof(Role), typeof(Transfer), typeof(Length), typeof(Mode) })
            {
                var values = Enum.GetValues(type).Cast<object>().Select(Convert.ToInt32);
                if (Enum.GetUnderlyingType(type) != typeof(int) || !values.SequenceEqual(Enumerable.Range(0, Enum.GetNames(type).Length)))
                    throw new InvalidDataException("Non-contiguous policy enum");
                Console.WriteLine(string.Join(",", Enum.GetNames(type)));
            }
            return 0;
        }

        if (args is ["century-cil"])
        {
            var method = typeof(Century).GetMethod("Expand")!;
            var body = method.GetMethodBody()!;
            if (!method.IsStatic || method.IsGenericMethod || method.ReturnType != typeof(int) ||
                body.ExceptionHandlingClauses.Count != 0 ||
                !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(int), typeof(long), typeof(long), typeof(int) }))
                throw new InvalidDataException("Unexpected century metadata");
            Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
            return 0;
        }
        if (args is ["status-cil"])
        {
            var method = typeof(StatusDigits).GetMethod("Combine")!;
            var body = method.GetMethodBody()!;
            if (!method.IsStatic || method.IsGenericMethod || method.ReturnType != typeof(int) ||
                body.ExceptionHandlingClauses.Count != 0 ||
                !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(int), typeof(int), typeof(int) }))
                throw new InvalidDataException("Unexpected status metadata");
            Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
            return 0;
        }
        Type? tableType = args switch
        {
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
        if (tableType != null)
        {
            bool coding = args[0] is not ("gate-cil" or "guard-cil" or "capability-cil");
            int arity = tableType == typeof(TagTable) || tableType == typeof(ExtClassTable) ? 1 : 2;
            var method = tableType.GetMethod(coding ? "Step" : "Lookup")!;
            var body = method.GetMethodBody()!;
            var field = tableType.GetField(coding ? "Cells" : "Table",
                System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
            if (method.Module != field.Module || !field.IsInitOnly || !method.IsStatic ||
                method.ReturnType != typeof(int) || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
                !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(Enumerable.Repeat(typeof(int), arity)))
                throw new InvalidDataException("Unexpected gate metadata");
            if (!BitConverter.IsLittleEndian) throw new PlatformNotSupportedException();
            Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
            Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)));
            Console.WriteLine(string.Join(",", (int[])field.GetValue(null)!));
            return 0;
        }

        if (args is ["policy"])
        {
            foreach (var role in Enum.GetValues<Role>())
                foreach (var te in Enum.GetValues<Transfer>())
                    foreach (var cl in Enum.GetValues<Length>())
                        Console.WriteLine(Policy.Select(role, te, cl));
            return 0;
        }
        return 2;
    }
}
