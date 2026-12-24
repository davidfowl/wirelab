// Generated from lean/Expect.lean. Each row covers grant, hint and terminal.
static class Gate {
    public const int MaximumInterim = 16;
    static readonly int[] Table = { 1, 0, 2, 0, 0, 2 };
    public static int Lookup(int sent, int kind) => Table[sent * 3 + kind];
    public static int Step(bool sent, int status, int seen) =>
        seen >= MaximumInterim ? 2 :
        Lookup(sent ? 1 : 0, status == 100 ? 0 : status is >= 102 and < 200 ? 1 : 2);
}
