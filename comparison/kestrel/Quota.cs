// The argument counts previously admitted exchanges on this connection.
// Keep the decision and update functions pure for extraction from the assembly.
public static class Quota
{
    public static bool Admit(uint used) => used < 100u;
    public static bool AllowReuse(uint used) => used < 99u;
    public static uint Debit(uint used) => checked(used + 1u);
}
