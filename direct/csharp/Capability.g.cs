// Generated from lean/Capability.lean. Columns are supported and unsupported.
static class Capability {
    static readonly int[] Table = { 0, 400, 0, 400, 0, 501, 400, 400, 400, 400, 400, 400 };
    public static int Lookup(int mode, int unsupported) => Table[mode * 2 + unsupported];
}
