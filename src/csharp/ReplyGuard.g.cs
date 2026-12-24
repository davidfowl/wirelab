// Generated from lean/ReplyGuard.lean. Columns count framing field kinds.
static class ReplyGuard {
    static readonly int[] Table = { 1, 1, 0, 1, 0, 0 };
    public static int Lookup(int row, int column) => Table[row * 3 + column];
    public static bool Allows(int status, bool sized, bool coded) =>
        Lookup(status < 200 || status == 204 ? 1 : 0, (sized ? 1 : 0) + (coded ? 1 : 0)) == 1;
}
