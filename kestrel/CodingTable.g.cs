// Generated from lean/Codings.lean via generate.py. Columns are other, chunked.
static class CodingTable {
    private static readonly int[] Cells = { 1, 2, 1, 2, 3, 4, 3, 4, 4, 4 };
    public static int Step(int state, int column) => Cells[state * 2 + column];
}
