// Generated from lean/DateGate.lean. Rows: absent, passes, fails. Columns: date inactive, active.
static class DateGateTable {
    private static readonly int[] Cells = { 0, 1, 0, 0, 1, 1 };
    public static int Step(int tag,int date) => Cells[tag * 2 + date];
}
