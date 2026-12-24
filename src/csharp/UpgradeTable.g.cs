// Generated from lean/Upgrade.lean. Columns are other, exact match. Skip empty members.
static class UpgradeTable {
    private static readonly int[] Cells = { 2, 1, 3, 3, 2, 3, 3, 3 };
    public static int Step(int state, int match) => Cells[state * 2 + match];
}
