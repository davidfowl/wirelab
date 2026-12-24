// The argument counts previously admitted exchanges on this connection.
// Keep the decision and update functions pure for extraction from the assembly.
public static class Quota
{
    public static bool Admit(uint used) => used < Http11.Limits.Requests;
    public static bool AllowReuse(uint used) => used < Http11.Limits.Requests - 1;
    public static uint Debit(uint used) => checked(used + 1u);
}
